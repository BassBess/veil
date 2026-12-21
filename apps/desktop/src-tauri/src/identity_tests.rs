#[cfg(test)]
mod tests {
    use crate::protection::{SessionVault, find_matches};
    use crate::review::ReviewedEntity;

    #[test]
    fn name_case_and_whitespace_reuse_short_tokens() {
        let mut data = SessionVault::default();
        let first = data.save_identity("PERSON", "John Smith", "").unwrap();
        let same = data
            .save_identity("PERSON", "  john   smith  ", "")
            .unwrap();
        assert_eq!(first.id, same.id);
        assert_eq!(first.pseudonym, "PERSON_001");
        assert_eq!(
            data.save_identity("PERSON", "Jane Doe", "")
                .unwrap()
                .pseudonym,
            "PERSON_002"
        );
        assert_eq!(
            data.save_identity("EMAIL_ADDRESS", "john@example.com", "")
                .unwrap()
                .pseudonym,
            "EMAIL_001"
        );
    }

    #[test]
    fn saved_identity_finds_full_mentions_with_unicode_offsets() {
        let mut data = SessionVault::default();
        let identity = data.save_identity("PERSON", "John", "").unwrap();
        let hits = find_matches([identity], "\u{1f600} John met JOHN and Johnson", None).unwrap().matches;
        assert_eq!(hits.len(), 1);
        assert_eq!((hits[0].start, hits[0].end), (2, 6));
        let result = data
            .process(
                "\u{1f600} John met JOHN and Johnson".into(),
                hits,
                "pseudonymize",
            )
            .unwrap();
        assert_eq!(
            result.text,
            "\u{1f600} PERSON_001 met JOHN and Johnson"
        );
    }

    #[test]
    fn vault_matching_filters_categories_resolves_overlaps_and_bounds_unicode() {
        use crate::protection::SavedIdentity;
        let identity = |original: &str, category: &str| SavedIdentity {
            id: String::new(), pseudonym: String::new(), original: original.into(), entity_type: category.into(),
        };
        let mut values = (0..7000).map(|index| identity(&format!("Fictional name {index}"), "PERSON")).collect::<Vec<_>>();
        values.extend([identity("Mira", "PERSON"), identity("Mira Vale", "PERSON"), identity("Mira Vale", "ORGANIZATION")]);
        assert!(find_matches([identity("👩", "PERSON")], "👩\u{200D}💻", None).unwrap().matches.is_empty());
        let mut source = "🧪 Mira Vale; Mira; Mira\u{301}; mira; _Mira.".to_string();
        source.push_str(&" Fictional filler.".repeat(15_000));
        let started = std::time::Instant::now();
        let result = find_matches(values.clone(), &source, None).unwrap();
        eprintln!("Vault literal matching, {} bytes and {} identities: {:?}", source.len(), values.len(), started.elapsed());
        assert_eq!(result.ambiguous, 1);
        assert_eq!(result.matches.len(), 1);
        assert_eq!(result.matches[0].text, "Mira");
        let filtered = find_matches(values, &source, Some(&["PERSON".into()])).unwrap();
        assert_eq!(filtered.ambiguous, 0);
        assert_eq!(filtered.matches.len(), 2);
        assert_eq!((filtered.matches[0].start, filtered.matches[0].end), (2, 11));
        assert_eq!(filtered.matches[0].text, "Mira Vale");
    }

    #[test]
    fn existing_literal_label_does_not_collide_with_new_identity() {
        let mut data = SessionVault::default();
        let result = data
            .process(
                "PERSON_001 John".into(),
                vec![ReviewedEntity {
                    id: "1".into(),
                    entity_type: "PERSON".into(),
                    text: "John".into(),
                    start: 11,
                    end: 15,
                }],
                "pseudonymize",
            )
            .unwrap();
        assert_eq!(result.text, "PERSON_001 PERSON_002");
    }
}
