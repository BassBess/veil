//! Document-local proposals generated and revalidated against exact reviewed spans.
use crate::review::{ReviewedEntity, validate_spans};
use serde::Serialize;
use sha2::{Digest, Sha256};
use std::collections::{BTreeMap, HashMap, HashSet};

#[derive(Serialize)]
pub(crate) struct LinkProposal {
    pub id: String,
    pub representative: String,
    pub members: Vec<String>,
    pub category: &'static str,
    pub reasons: Vec<&'static str>,
    pub separate: bool,
}

struct Group {
    representative: usize,
    members: Vec<usize>,
    reasons: Vec<&'static str>,
    separate: bool,
}

#[derive(Default)]
pub(crate) struct LinkedMentions {
    representatives: HashMap<String, usize>,
    distinct: HashSet<String>,
}

impl LinkedMentions {
    pub(crate) fn group_ordinal(&self, mention: &ReviewedEntity) -> Option<usize> {
        self.representatives.get(&mention.id).copied()
    }

    pub(crate) fn representative<'a>(
        &self, mention: &'a ReviewedEntity, approved: &'a [ReviewedEntity],
    ) -> &'a ReviewedEntity {
        self.representatives.get(&mention.id).map_or(mention, |&index| &approved[index])
    }

    pub(crate) fn aliases<'a>(&self, approved: &'a [ReviewedEntity])
        -> impl Iterator<Item = (&'a ReviewedEntity, &'a ReviewedEntity)> {
        approved.iter().filter_map(move |item| {
            let representative = self.representative(item, approved);
            (representative.id != item.id).then_some((item, representative))
        })
    }

    pub(crate) fn separate(&self, mention: &ReviewedEntity) -> bool {
        self.distinct.contains(&mention.id)
    }
}

fn name_words(text: &str) -> Option<Vec<&str>> {
    if text.chars().count() > 128 || text.contains(['\n', '\r']) {
        return None;
    }
    let words: Vec<_> = text.split_whitespace().collect();
    (1..=8).contains(&words.len()).then_some(words)
}

fn title(word: &str) -> bool {
    matches!(word.trim_end_matches('.').to_lowercase().as_str(),
        "mr" | "mrs" | "ms" | "dr" | "prof" | "mme" | "m" | "sr" | "sra" |
        "dra" | "السيد" | "السيدة" | "الدكتور" | "الدكتورة" | "الأستاذ" | "الأستاذة")
}

fn person_initial(word: &str) -> Option<char> {
    let body = word.strip_suffix('.')?;
    let mut chars = body.chars();
    let value = chars.next()?;
    (value.is_uppercase() && chars.next().is_none()).then_some(value)
}

fn proper_word(word: &str) -> bool {
    word.chars().next().is_some_and(|c| c.is_uppercase() || ('\u{0620}'..='\u{06ff}').contains(&c))
        && !word.chars().any(|c| c.is_ascii_digit() || "&/;,()!?".contains(c))
}

fn groups(source: &str, approved: &[ReviewedEntity]) -> Vec<Group> {
    let byte_boundaries: Vec<_> = source.char_indices().map(|(byte, _)| byte)
        .chain(std::iter::once(source.len())).collect();
    let mut people = HashMap::<String, BTreeMap<String, usize>>::new();
    let mut given_names = HashMap::<String, BTreeMap<String, usize>>::new();
    let mut org_prefixes = HashMap::<String, BTreeMap<String, usize>>::new();
    let mut org_initials = HashMap::<String, BTreeMap<String, usize>>::new();
    let mut declared = HashSet::new();
    let mut repeated = BTreeMap::<(&str, String), Vec<usize>>::new();

    for (index, item) in approved.iter().enumerate() {
        if matches!(item.entity_type.as_str(), "PERSON" | "ORGANIZATION" | "FAMILY_NAME" | "GIVEN_NAME") {
            repeated.entry((&item.entity_type, crate::protection::identity_key(&item.entity_type, &item.text)))
                .or_default().push(index);
        }
        let Some(words) = name_words(&item.text) else { continue };
        if words.len() < 2 || !proper_word(words[0]) {
            continue;
        }
        match item.entity_type.as_str() {
            "PERSON" if !title(words[0]) && person_initial(words[0]).is_none()
                && proper_word(words[words.len() - 1]) => {
                people.entry(words[words.len() - 1].to_lowercase()).or_default()
                    .entry(crate::protection::identity_key("PERSON", &item.text)).or_insert(index);
                given_names.entry(words[0].to_lowercase()).or_default()
                    .entry(crate::protection::identity_key("PERSON", &item.text)).or_insert(index);
            }
            "ORGANIZATION" => {
                let identity = crate::protection::identity_key("ORGANIZATION", &item.text);
                org_prefixes.entry(words[0].to_lowercase()).or_default()
                    .entry(identity.clone()).or_insert(index);
                let acronym: String = words.iter().filter_map(|word| word.chars().next())
                    .map(|c| c.to_ascii_uppercase()).collect();
                if (2..=8).contains(&acronym.len()) && acronym.bytes().all(|b| b.is_ascii_uppercase()) {
                    let end = byte_boundaries[item.end];
                    if source[end..].trim_start_matches([' ', '\t'])
                        .strip_prefix('(').and_then(|suffix| suffix.strip_prefix(&acronym))
                        .is_some_and(|suffix| suffix.starts_with(')'))
                    {
                        declared.insert(identity.clone());
                    }
                    org_initials.entry(acronym).or_default().entry(identity).or_insert(index);
                }
            }
            _ => {}
        }
    }
    let unique = |indexes: Option<&BTreeMap<String, usize>>| {
        indexes.filter(|map| map.len() == 1).and_then(|map| map.values().next().copied())
    };
    let mut collected = BTreeMap::<usize, Group>::new();
    for (index, item) in approved.iter().enumerate() {
        let Some(words) = name_words(&item.text) else { continue };
        let last = words[words.len() - 1];
        let surname = || unique(people.get(&last.to_lowercase()));
        let (representative, reason) = match (item.entity_type.as_str(), words.as_slice()) {
            ("PERSON" | "FAMILY_NAME", [_]) if proper_word(last) =>
                (surname(), "unique_surname"),
            ("GIVEN_NAME", [first]) if proper_word(first) => {
                let found = unique(given_names.get(&first.to_lowercase())).filter(|&other| {
                    item.start.checked_sub(approved[other].end).is_some_and(|gap| gap <= 512)
                });
                (found, "nearby_unique_given_name")
            }
            ("PERSON", [first, last]) if title(first) || person_initial(first).is_some() => {
                let found = surname().filter(|&other| {
                    person_initial(first).is_none_or(|initial| approved[other].text.starts_with(initial))
                });
                (found, if title(first) { "title_and_surname" } else { "initial_and_surname" })
            }
            ("ORGANIZATION", [word]) if proper_word(word) => {
                if word.len() >= 2 && word.bytes().all(|c| c.is_ascii_uppercase()) {
                    let found = org_initials.get(*word).filter(|map| map.len() == 1)
                        .and_then(|map| map.iter().next())
                        .filter(|(identity, _)| declared.contains(*identity))
                        .map(|(_, &index)| index);
                    (found, "declared_acronym")
                } else {
                    (unique(org_prefixes.get(&word.to_lowercase())), "unique_organization_short_name")
                }
            }
            _ => continue,
        };
        let Some(representative) = representative.filter(|other| *other != index) else { continue };
        let entry = collected.entry(representative).or_insert_with(|| Group {
            representative, members: vec![representative], reasons: Vec::new(), separate: false,
        });
        entry.members.push(index);
        if !entry.reasons.contains(&reason) {
            entry.reasons.push(reason);
        }
    }
    collected.into_values().chain(repeated.into_values().filter(|members| members.len() > 1)
        .map(|members| Group { representative: members[0], members, reasons: vec!["same_spelling"], separate: true }))
        .collect()
}

fn bind(hash: &mut Sha256, value: &str) {
    hash.update(value.len().to_be_bytes());
    hash.update(value.as_bytes());
}

fn group_id(source_hash: &Sha256, approved: &[ReviewedEntity], group: &Group) -> String {
    let mut digest = source_hash.clone();
    digest.update([u8::from(group.separate)]);
    for &index in &group.members {
        let item = &approved[index];
        bind(&mut digest, &item.id);
        bind(&mut digest, &item.entity_type);
        digest.update(item.start.to_be_bytes());
        digest.update(item.end.to_be_bytes());
    }
    format!("{:x}", digest.finalize())
}

fn source_hash(text: &str, project: &str) -> Sha256 {
    let mut digest = Sha256::new();
    bind(&mut digest, "veil/document-links/v1");
    bind(&mut digest, project);
    bind(&mut digest, text);
    digest
}

#[tauri::command]
pub(crate) fn propose_identity_links(
    text: String, detections: Vec<ReviewedEntity>, project_id: Option<String>,
) -> Result<Vec<LinkProposal>, String> {
    let approved = validate_spans(&text, detections)?;
    let hash = source_hash(&text, project_id.as_deref().unwrap_or("default"));
    Ok(groups(&text, &approved).into_iter().map(|group| {
        let representative = &approved[group.representative];
        LinkProposal {
            id: group_id(&hash, &approved, &group),
            representative: representative.id.clone(),
            members: group.members.iter().map(|&index| approved[index].id.clone()).collect(),
            category: match representative.entity_type.as_str() {
                "ORGANIZATION" => "ORGANIZATION",
                "FAMILY_NAME" => "FAMILY_NAME",
                "GIVEN_NAME" => "GIVEN_NAME",
                _ => "PERSON",
            },
            reasons: group.reasons,
            separate: group.separate,
        }
    }).collect())
}

pub(crate) fn confirmed_links(
    text: &str, project: &str, approved: &[ReviewedEntity], confirmed: &[String],
) -> Result<LinkedMentions, String> {
    let mut links = LinkedMentions::default();
    if confirmed.is_empty() {
        return Ok(links);
    }
    if confirmed.len() > approved.len() {
        return Err("Too many confirmed identity links".into());
    }
    let mut requested: HashSet<_> = confirmed.iter().map(String::as_str).collect();
    if requested.len() != confirmed.len() || confirmed.iter().any(|id| id.len() != 64 || !id.bytes().all(|byte| byte.is_ascii_hexdigit())) {
        return Err("Invalid or duplicate identity confirmation".into());
    }
    let hash = source_hash(text, project);
    let mut used = HashSet::new();
    for group in groups(text, approved) {
        if requested.remove(group_id(&hash, approved, &group).as_str()) {
            for index in group.members {
                let id = &approved[index].id;
                if !used.insert(id) {
                    return Err("One occurrence belongs to multiple identity groups".into());
                }
                if group.separate {
                    links.distinct.insert(id.clone());
                } else {
                    links.representatives.insert(id.clone(), group.representative);
                }
            }
        }
    }
    if !requested.is_empty() {
        return Err("Identity links no longer match the reviewed document. Review the links again.".into());
    }
    Ok(links)
}

#[cfg(test)]
pub(crate) mod tests {
    use super::*;

    pub(crate) fn occurrence(text: &str, value: &str, index: usize, entity_type: &str) -> ReviewedEntity {
        let (byte, _) = text.match_indices(value).nth(index).unwrap();
        let start = text[..byte].chars().count();
        ReviewedEntity { id: format!("{start}"), entity_type: entity_type.into(), text: value.into(),
            start, end: start + value.chars().count() }
    }

    #[test]
    fn requires_a_confirmed_group_bound_to_current_source_project_and_categories() {
        let text = "🧪 Éva O’Neill replied.\nO’Neill";
        let full = occurrence(text, "Éva O’Neill", 0, "PERSON");
        let alias = occurrence(text, "O’Neill", 1, "FAMILY_NAME");
        let approved = vec![full.clone(), alias.clone()];
        let proposals = propose_identity_links(text.into(), approved.clone(), Some("example".into())).unwrap();
        assert_eq!(proposals.len(), 1);
        let ids = [proposals[0].id.clone()];
        let none = confirmed_links(text, "example", &approved, &[]).unwrap();
        assert_eq!(none.representative(&alias, &approved).id, alias.id);
        let links = confirmed_links(text, "example", &approved, &ids).unwrap();
        assert_eq!(links.representative(&alias, &approved).id, full.id);
        assert!(confirmed_links(&format!("{text}."), "example", &approved, &ids).is_err());
        assert!(confirmed_links(text, "other", &approved, &ids).is_err());
        assert!(confirmed_links(text, "example", &[full.clone()], &ids).is_err());
        assert!(confirmed_links(text, "example", &approved, &[ids[0].clone(), ids[0].clone()]).is_err());
        assert!(confirmed_links(text, "example", &approved, &["f".repeat(64)]).is_err());
        let forged = ReviewedEntity { entity_type: "COUNTRY".into(), ..alias };
        assert!(confirmed_links(text, "example", &[full, forged], &ids).is_err());
    }

    #[test]
    fn ambiguous_surname_and_competing_acronyms_propose_no_join() {
        let text = "Nadia Vale and Jo Vale met Vale. Amber City Council (ACC) and Anchor Care Centre (ACC).";
        let approved = vec![
            occurrence(text, "Nadia Vale", 0, "PERSON"), occurrence(text, "Jo Vale", 0, "PERSON"),
            occurrence(text, "Vale", 2, "FAMILY_NAME"), occurrence(text, "Amber City Council", 0, "ORGANIZATION"),
            occurrence(text, "Anchor Care Centre", 0, "ORGANIZATION"), occurrence(text, "ACC", 1, "ORGANIZATION"),
        ];
        assert!(propose_identity_links(text.into(), approved, None).unwrap().is_empty());
    }

    #[test]
    fn declared_acronym_and_separate_homonyms_are_distinct_proposals() {
        let text = "Harbor Health Network (HHN). Alex Martin called a different Alex Martin. Jordan visited Jordan.";
        let approved = validate_spans(text, vec![
            occurrence(text, "Harbor Health Network", 0, "ORGANIZATION"),
            occurrence(text, "HHN", 0, "ORGANIZATION"), occurrence(text, "Alex Martin", 0, "PERSON"),
            occurrence(text, "Alex Martin", 1, "PERSON"), occurrence(text, "Jordan", 0, "PERSON"),
            occurrence(text, "Jordan", 1, "COUNTRY"),
        ]).unwrap();
        let proposals = propose_identity_links(text.into(), approved.clone(), None).unwrap();
        assert_eq!(proposals.len(), 2);
        assert_eq!(proposals[0].reasons, ["declared_acronym"]);
        assert!(proposals[1].separate);
        let links = confirmed_links(text, "default", &approved, &[proposals[1].id.clone()]).unwrap();
        assert!(links.separate(&approved[2]) && links.separate(&approved[3]));
        assert!(!links.separate(&approved[4]));
    }

    #[test]
    fn equivalent_organizations_and_typed_given_names_keep_local_evidence() {
        let text = "Harbor Health Network spoke. Harbor Health Network (HHN). Harbor called. Nadia Vale spoke. Nadia answered.";
        let spans = vec![
            occurrence(text, "Harbor Health Network", 0, "ORGANIZATION"),
            occurrence(text, "Harbor Health Network", 1, "ORGANIZATION"),
            occurrence(text, "HHN", 0, "ORGANIZATION"),
            occurrence(text, "Harbor", 2, "ORGANIZATION"),
            occurrence(text, "Nadia Vale", 0, "PERSON"),
            occurrence(text, "Nadia", 1, "GIVEN_NAME"),
        ];
        let proposals = propose_identity_links(text.into(), spans.clone(), None).unwrap();
        assert!(proposals.iter().any(|p| p.members == [spans[0].id.clone(), spans[2].id.clone(), spans[3].id.clone()]));
        assert!(proposals.iter().any(|p| p.reasons == ["nearby_unique_given_name"]));
        let other = "Nadia Vale met Nadia Reed. Nadia replied.";
        let ambiguous = vec![occurrence(other, "Nadia Vale", 0, "PERSON"),
            occurrence(other, "Nadia Reed", 0, "PERSON"), occurrence(other, "Nadia", 2, "GIVEN_NAME")];
        assert!(propose_identity_links(other.into(), ambiguous, None).unwrap().is_empty());
    }

    #[test]
    fn proposals_keep_abstract_identity_separate_from_each_surface_form() {
        let text = "Éva O’Neill met Dr. O’Neill. É. O’Neill called Northbridge Consulting. +                    Northbridge replied. اجتمعت ليلى منصور مع الفريق. ثم تحدثت منصور.";
        let full = occurrence(text, "Éva O’Neill", 0, "PERSON");
        let title = occurrence(text, "Dr. O’Neill", 0, "PERSON");
        let initial = occurrence(text, "É. O’Neill", 0, "PERSON");
        let organization = occurrence(text, "Northbridge Consulting", 0, "ORGANIZATION");
        let short = occurrence(text, "Northbridge", 1, "ORGANIZATION");
        let arabic = occurrence(text, "ليلى منصور", 0, "PERSON");
        let surname = occurrence(text, "منصور", 1, "FAMILY_NAME");
        let proposals = propose_identity_links(
            text.into(),
            vec![full.clone(), title.clone(), initial.clone(), organization.clone(),
                 short.clone(), arabic.clone(), surname.clone()],
            None,
        ).unwrap();
        assert_eq!(proposals.len(), 3);
        assert_eq!(proposals[0].members, [full.id, title.id, initial.id]);
        assert_eq!(proposals[1].members, [organization.id, short.id]);
        assert_eq!(proposals[2].members, [arabic.id, surname.id]);
    }
}
