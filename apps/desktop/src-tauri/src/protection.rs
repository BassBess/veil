use crate::review::ReviewedEntity;
use crate::database::{self, Mode};
#[cfg(test)]
use crate::vault_storage::UnlockedVault;
use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::sync::Mutex;
#[cfg(test)]
use std::sync::OnceLock;
use tauri::{Manager, State};
use tauri_plugin_dialog::DialogExt;
use zeroize::Zeroizing;

#[derive(Clone, Serialize, Deserialize)]
pub struct ProcessedRecord {
    pub(crate) id: String,
    pub(crate) mode: String,
    pub(crate) text: String,
    pub(crate) count: usize,
    #[serde(skip)]
    pub(crate) export_replacements: Vec<crate::docx::Replacement>,
}

#[derive(Serialize)]
pub struct ProcessedResponse {
    #[serde(flatten)]
    record: ProcessedRecord,
    replacements: Vec<crate::docx::Replacement>,
    verification: crate::export_review::Verification,
    bracketed_pseudonyms: bool,
}

impl ProcessedResponse {
    fn new(mut record: ProcessedRecord, verification: crate::export_review::Verification) -> Self {
        let replacements = std::mem::take(&mut record.export_replacements);
        Self {
            bracketed_pseudonyms: record.mode == "pseudonymize",
            record,
            replacements,
            verification,
        }
    }
}

#[derive(Clone, Serialize, Deserialize)]
pub(crate) struct StoredRecord {
    pub(crate) public: ProcessedRecord,
    pub(crate) original: Option<String>,
}

#[derive(Clone, Serialize, Deserialize)]
pub struct SavedIdentity {
    pub(crate) id: String,
    pub(crate) entity_type: String,
    pub(crate) original: String,
    pub(crate) pseudonym: String,
}

#[derive(Clone, Default, Serialize, Deserialize)]
pub struct SessionVault {
    #[cfg(test)]
    #[serde(skip)]
    project_index: OnceLock<HashMap<String, usize>>,
    #[cfg(test)]
    #[serde(skip)]
    identity_index: OnceLock<HashMap<(String, String), usize>>,
    #[serde(default)]
    pub(crate) projects: Vec<VaultProject>,
    pub(crate) records: Vec<StoredRecord>,
    pub(crate) pseudonyms: Vec<SavedIdentity>,
    #[serde(default)]
    pub(crate) counters: HashMap<String, usize>,
    #[serde(default)]
    pub(crate) rules: Vec<DetectionRule>,
}

#[derive(Clone, Serialize, Deserialize)]
pub(crate) struct VaultProject {
    pub(crate) id: String,
    pub(crate) name: String,
    pub(crate) data: SessionVault,
}

#[derive(Serialize)]
pub struct ProjectSummary {
    pub(crate) id: String,
    pub(crate) name: String,
    pub(crate) documents: usize,
    pub(crate) identities: usize,
}

#[cfg(test)]
impl SessionVault {
    fn project_position(&self, id: &str) -> Result<usize, String> {
        self.project_index
            .get_or_init(|| {
                self.projects
                    .iter()
                    .enumerate()
                    .map(|(index, project)| (project.id.clone(), index))
                    .collect()
            })
            .get(id)
            .copied()
            .ok_or_else(|| "Project not found. Select an existing project.".into())
    }

    fn project(&self, id: Option<&str>) -> Result<&SessionVault, String> {
        match id.unwrap_or("default") {
            "default" => Ok(self),
            id => Ok(&self.projects[self.project_position(id)?].data),
        }
    }

    pub(crate) fn update_project<T>(
        &mut self,
        id: Option<&str>,
        change: impl FnOnce(&mut SessionVault) -> Result<T, String>,
    ) -> Result<T, String> {
        if id.unwrap_or("default") == "default" {
            return change(self);
        }
        let position = self.project_position(id.unwrap_or("default"))?;
        let project = &mut self.projects[position];
        // Allocate tokens across the Vault, but resolve identities only within the project.
        project.data.counters = self.counters.clone();
        let result = change(&mut project.data)?;
        self.counters = project.data.counters.clone();
        Ok(result)
    }

    pub(crate) fn create_project(&mut self, name: String) -> Result<String, String> {
        let name = name.trim();
        if name.is_empty() || name.chars().count() > 80 {
            return Err("Enter a project name of 1–80 characters".into());
        }
        if self.projects.len() >= 100 {
            return Err("The Vault supports up to 100 projects".into());
        }
        if name.eq_ignore_ascii_case("General")
            || self
                .projects
                .iter()
                .any(|p| p.name.to_lowercase() == name.to_lowercase())
        {
            return Err("A project with this name already exists".into());
        }
        let id = uuid::Uuid::new_v4().to_string();
        self.project_index.take();
        self.projects.push(VaultProject {
            id: id.clone(),
            name: name.into(),
            data: SessionVault::default(),
        });
        Ok(id)
    }
    pub(crate) fn delete_project(&mut self, id: &str, confirmation: &str) -> Result<(), String> {
        if id == "default" {
            return Err("The General project cannot be deleted".into());
        }
        let position = self.project_position(id)?;
        if confirmation != self.projects[position].name {
            return Err("Type the project name exactly to confirm deletion".into());
        }
        self.projects.remove(position);
        self.project_index.take();
        // Vault-wide counters remain reserved after deleting a project.
        Ok(())
    }
}

#[derive(Default)]
pub struct VaultState(Mutex<VaultSession>);

#[derive(Default)]
struct VaultSession {
    opened: Option<database::Vault>,
    checked_auto_open: bool,
    epoch: u64,
}

impl VaultSession {
    fn advance(&mut self) -> Result<(), String> {
        self.epoch = self
            .epoch
            .checked_add(1)
            .ok_or("Vault session generation exhausted")?;
        Ok(())
    }

    fn verify_epoch(&self, expected: u64) -> Result<(), String> {
        if self.epoch != expected {
            return Err("The Vault session changed. Start the action again.".into());
        }
        Ok(())
    }
}

impl VaultState {
    fn enter(&self) -> Result<std::sync::MutexGuard<'_, VaultSession>, String> {
        self.0.lock().map_err(|_| "The Vault is unavailable".into())
    }

    fn read<T>(
        &self,
        read: impl FnOnce(&database::Vault) -> Result<T, String>,
    ) -> Result<T, String> {
        read(
            self.enter()?
                .opened
                .as_ref()
                .ok_or("Unlock the Vault first")?,
        )
    }

    fn write<T>(
        &self,
        change: impl FnOnce(&mut database::Vault) -> Result<T, String>,
    ) -> Result<T, String> {
        change(
            self.enter()?
                .opened
                .as_mut()
                .ok_or("Unlock the Vault first")?,
        )
    }
}

#[tauri::command]
pub async fn verify_vault_integrity(app: tauri::AppHandle) -> Result<(), String> {
    tauri::async_runtime::spawn_blocking(move || {
        app.state::<VaultState>().read(database::Vault::verify_integrity)
    }).await.map_err(|_| "The Vault integrity check stopped unexpectedly".to_string())?
}

#[tauri::command]
pub fn list_projects(vault: State<'_, VaultState>) -> Result<Vec<ProjectSummary>, String> {
    vault.read(|opened| opened.repo.projects())
}

#[tauri::command]
pub fn create_project(name: String, vault: State<'_, VaultState>) -> Result<String, String> {
    vault.write(|opened| opened.repo.create_project(name))
}

#[tauri::command]
pub fn rename_project(
    project_id: String,
    name: String,
    vault: State<'_, VaultState>,
) -> Result<String, String> {
    vault.write(|opened| opened.repo.rename_project(&project_id, &name))
}

#[tauri::command]
pub fn delete_project(
    project_id: String,
    confirmation: String,
    vault: State<'_, VaultState>,
) -> Result<(), String> {
    vault.write(|opened| opened.repo.delete_project(&project_id, &confirmation))
}

pub(crate) fn identity_key(category: &str, value: &str) -> String {
    if CATEGORIES.iter().any(|entry| entry.code == category && entry.fold_identity) {
        value.split_whitespace().collect::<Vec<_>>().join(" ").to_lowercase()
    } else {
        value.trim().to_string()
    }
}

#[derive(Deserialize)]
pub(crate) struct Category {
    pub code: String,
    pub prefix: String,
    pub fold_identity: bool,
    aliases: Vec<String>,
}

pub(crate) static CATEGORIES: std::sync::LazyLock<Vec<Category>> = std::sync::LazyLock::new(|| {
    serde_json::from_str(include_str!("../../../../engines/python/veil_engine/entities.json"))
        .expect("valid bundled entity taxonomy")
});

pub(crate) fn category_prefix(category: &str) -> Option<&'static str> {
    CATEGORIES.iter().find(|entry| entry.code == category).map(|entry| entry.prefix.as_str())
}

pub(crate) fn canonical_category(category: &str) -> &str {
    let code = category.strip_prefix("CUSTOM_").unwrap_or(category);
    CATEGORIES.iter().find(|entry| entry.code == code
        || (code == category && entry.aliases.iter().any(|alias| alias == code)))
        .map_or(category, |entry| entry.code.as_str())
}

pub(crate) fn project_name_key(name: &str) -> Result<String, String> {
    if name.is_empty() || name.chars().count() > 80 {
        return Err("Enter a project name of 1–80 characters".into());
    }
    if name.eq_ignore_ascii_case("General") {
        return Err("A project with this name already exists".into());
    }
    Ok(name.to_lowercase())
}

pub(crate) fn mapping_value<'a>(
    category: &str,
    value: &'a str,
) -> Result<(&'a str, String), String> {
    if category_prefix(category).is_none() && !crate::review::custom_entity(category) {
        return Err("Unsupported identity category".into());
    }
    identity_value(category, value)
}

fn identity_value<'a>(category: &str, value: &'a str) -> Result<(&'a str, String), String> {
    let original = value.trim();
    if original.is_empty() || original.len() > 10_000 {
        return Err("Enter an identity between 1 and 10,000 bytes".into());
    }
    Ok((original, identity_key(category, original)))
}

pub(crate) fn next_token(
    mut counter: i64,
    prefix: &str,
    source: &str,
) -> Result<(i64, String), String> {
    loop {
        counter = counter
            .checked_add(1)
            .ok_or("Pseudonym counter is exhausted")?;
        let candidate = format!("{prefix}_{counter:03}");
        if !source.contains(&candidate) {
            return Ok((counter, candidate));
        }
    }
}

#[derive(Default)]
struct TemporaryMappings {
    tokens: HashMap<(String, String), String>,
    counters: HashMap<String, i64>,
}

fn document_numeric_key(category: &str, value: &str) -> Option<String> {
    let digits_only = category == "CREDIT_CARD";
    if !digits_only && category != "PHONE_NUMBER" {
        return None;
    }
    let mut digits = String::new();
    let mut international = false;
    for (index, char) in value.trim().chars().enumerate() {
        match char {
            '0'..='9' => digits.push(char),
            '٠'..='٩' => digits.push(char::from(b'0' + (char as u32 - '٠' as u32) as u8)),
            '۰'..='۹' => digits.push(char::from(b'0' + (char as u32 - '۰' as u32) as u8)),
            '０'..='９' => digits.push(char::from(b'0' + (char as u32 - '０' as u32) as u8)),
            '-' | '‐' | '‑' | '–' | '−' | '－' => {}
            '+' | '＋' if !digits_only && index == 0 => international = true,
            '(' | ')' | '（' | '）' | '.' | '．' if !digits_only => {}
            value if value.is_whitespace() => {}
            _ => return None,
        }
    }
    let length = if digits_only { 13..=19 } else { 7..=15 };
    if !length.contains(&digits.len()) {
        return None;
    }
    if international {
        digits.insert(0, '+');
    }
    Some(digits)
}

impl TemporaryMappings {
    fn token(&mut self, entity: &ReviewedEntity, source: &str) -> Result<String, String> {
        let (_, value) = identity_value(&entity.entity_type, &entity.text)?;
        let value = document_numeric_key(&entity.entity_type, &entity.text).unwrap_or(value);
        let key = (entity.entity_type.clone(), value);
        if let Some(token) = self.tokens.get(&key) {
            return Ok(token.clone());
        }
        let token = self.allocate(&entity.entity_type, source)?;
        self.tokens.insert(key, token.clone());
        Ok(token)
    }

    fn allocate(&mut self, category: &str, source: &str) -> Result<String, String> {
        let prefix = if crate::review::custom_entity(category) {
            category
        } else {
            category_prefix(category).ok_or("Unsupported identity category")?
        };
        let counter = self.counters.entry(category.to_owned()).or_default();
        let (next, token) = next_token(*counter, prefix, source)?;
        *counter = next;
        Ok(token)
    }
}

/// The document workflow selects the mapping component and its storage boundary.
#[derive(Clone, Copy)]
pub(crate) enum MappingMode {
    Document,
    Vault,
}

impl MappingMode {
    fn resolve(mode: &str) -> Result<Self, String> {
        match mode {
            "anonymize" => Ok(Self::Document),
            "pseudonymize" => Ok(Self::Vault),
            _ => Err("Choose a valid processing mode".into()),
        }
    }

    pub(crate) fn components() -> [serde_json::Value; 2] {
        [
            serde_json::json!({"id": "document-mapping", "name": "Document-local tokens",
                "capabilities": ["entity_mapping"], "mandatory": true}),
            serde_json::json!({"id": "vault-mapping", "name": "Encrypted Vault identities",
                "capabilities": ["entity_mapping"], "mandatory": true}),
        ]
    }
}

trait EntityMapper {
    fn map_entity(&mut self, entity: &ReviewedEntity) -> Result<String, String>;
}

impl<F: FnMut(&ReviewedEntity) -> Result<String, String>> EntityMapper for F {
    fn map_entity(&mut self, entity: &ReviewedEntity) -> Result<String, String> {
        self(entity)
    }
}

pub(crate) fn approved_detections(
    text: &str,
    detections: Vec<ReviewedEntity>,
    mode: &str,
) -> Result<Vec<ReviewedEntity>, String> {
    MappingMode::resolve(mode)?;
    let approved = crate::review::validate_spans(text, detections)?;
    if approved.is_empty() {
        return Err("Accept at least one detection before processing".into());
    }
    Ok(approved)
}

pub(crate) fn render_processed(
    text: &str,
    approved: &[ReviewedEntity],
    mode: &str,
    mut replacement: impl FnMut(&ReviewedEntity) -> Result<String, String>,
) -> Result<ProcessedRecord, String> {
    let chars: Vec<char> = text.chars().collect();
    let mut output = String::new();
    let mut cursor = 0;
    let mut export_replacements = Vec::with_capacity(approved.len());
    for entity in approved {
        output.extend(chars[cursor..entity.start].iter());
        let token = replacement.map_entity(entity)?;
        output.push_str(&token);
        export_replacements.push(crate::docx::Replacement {
            start: entity.start,
            end: entity.end,
            text: entity.text.clone(),
            replacement: token,
        });
        cursor = entity.end;
    }
    output.extend(chars[cursor..].iter());
    Ok(ProcessedRecord {
        id: uuid::Uuid::new_v4().to_string(),
        mode: mode.into(),
        text: output,
        count: approved.len(),
        export_replacements,
    })
}

#[cfg(test)]
impl SessionVault {
    pub(crate) fn save_identity(
        &mut self,
        category: &str,
        original: &str,
        source: &str,
    ) -> Result<SavedIdentity, String> {
        let (original, normalized) = mapping_value(category, original)?;
        let prefix = category_prefix(category).unwrap_or(category);
        let key = (category.to_string(), normalized);
        let index = self.identity_index.get_or_init(|| {
            let mut index = HashMap::new();
            for (position, identity) in self.pseudonyms.iter().enumerate() {
                index
                    .entry((
                        identity.entity_type.clone(),
                        identity_key(&identity.entity_type, &identity.original),
                    ))
                    .or_insert(position);
            }
            index
        });
        if let Some(position) = index.get(&key) {
            return Ok(self.pseudonyms[*position].clone());
        }
        let counter = self.counters.entry(category.into()).or_default();
        let (next, pseudonym) = next_token(
            i64::try_from(*counter).map_err(|_| "Pseudonym counter is exhausted")?,
            prefix,
            source,
        )?;
        *counter = usize::try_from(next).map_err(|_| "Pseudonym counter is exhausted")?;
        let identity = SavedIdentity {
            id: uuid::Uuid::new_v4().to_string(),
            entity_type: category.into(),
            original: original.into(),
            pseudonym,
        };
        self.identity_index
            .get_mut()
            .expect("identity index initialized")
            .insert(key, self.pseudonyms.len());
        self.pseudonyms.push(identity.clone());
        Ok(identity)
    }

    pub(crate) fn process(
        &mut self,
        text: String,
        detections: Vec<ReviewedEntity>,
        mode: &str,
    ) -> Result<ProcessedRecord, String> {
        let approved = approved_detections(&text, detections, mode)?;
        if mode == "pseudonymize" && self.records.len() >= 100 {
            return Err("Document history is full. Clear history in the Vault; saved identities will be kept.".into());
        }
        let mut temporary = TemporaryMappings::default();
        let record = render_processed(&text, &approved, mode, |entity| {
            if mode == "anonymize" {
                temporary.token(entity, &text)
            } else {
                self.save_identity(&entity.entity_type, &entity.text, &text)
                    .map(|identity| identity.pseudonym)
            }
        })?;
        if mode == "anonymize" {
            return Ok(record);
        }
        self.records.push(StoredRecord {
            public: ProcessedRecord {
                export_replacements: Vec::new(),
                ..record.clone()
            },
            original: (mode == "pseudonymize").then_some(text),
        });
        Ok(record)
    }

    fn delete_identity(&mut self, id: &str) -> Result<(), String> {
        let index = self
            .pseudonyms
            .iter()
            .position(|identity| identity.id == id)
            .ok_or("Saved mapping not found in this project")?;
        self.pseudonyms.remove(index);
        self.identity_index.take();
        // Keep counters monotonic: old document tokens must never be reassigned.
        Ok(())
    }

    pub(crate) fn restore(&self, id: &str) -> Result<String, String> {
        self.records
            .iter()
            .find(|record| record.public.id == id)
            .ok_or("The record is no longer in the vault")?
            .original
            .clone()
            .ok_or_else(|| "Anonymized records cannot be restored".into())
    }
}

fn vault_path(app: &tauri::AppHandle) -> Result<std::path::PathBuf, String> {
    Ok(crate::veil_data_directory(app)?.join("identities.vault"))
}

#[derive(Serialize)]
pub struct VaultStatus {
    exists: bool,
    unlocked: bool,
    account_supported: bool,
    authentication_required: bool,
    needs_migration: bool,
    code_required: bool,
}

#[tauri::command]
pub async fn vault_status(app: tauri::AppHandle) -> Result<VaultStatus, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let path = vault_path(&app)?;
        current_vault_status(path, &app.state::<VaultState>())
    })
    .await
    .map_err(|_| "Unable to read Vault status")?
}

fn current_vault_status(
    path: std::path::PathBuf,
    vault: &VaultState,
) -> Result<VaultStatus, String> {
    let mut session = vault.enter()?;
    let mut needs_migration = false;
    let (exists, mode) = if let Some(opened) = &session.opened {
        (true, Some(opened.mode()))
    } else {
        match database::inspect(&path) {
            Ok(snapshot) => {
                let mode = snapshot.mode();
                needs_migration = snapshot.needs_migration();
                if !session.checked_auto_open
                    && mode == Some(Mode::Account)
                    && Mode::account_supported()
                {
                    session.checked_auto_open = true;
                    session.advance()?;
                    session.opened = Some(database::Vault::open(
                        path,
                        snapshot,
                        "",
                        false,
                        Mode::Account,
                    )?);
                    needs_migration = false;
                }
                (mode.is_some(), mode)
            }
            // Report an existing Vault so the UI never offers to create over corruption.
            Err(_) => (true, None),
        }
    };
    session.checked_auto_open = true;
    Ok(VaultStatus {
        exists,
        authentication_required: mode == Some(Mode::System),
        needs_migration,
        code_required: exists && (mode.is_none() || mode == Some(Mode::Passphrase)),
        account_supported: Mode::account_supported(),
        unlocked: session.opened.is_some(),
    })
}

#[tauri::command]
pub async fn unlock_vault(
    app: tauri::AppHandle,
    window: tauri::Window,
    password: String,
    create: bool,
    use_account: Option<bool>,
    require_authentication: Option<bool>,
    vault: State<'_, VaultState>,
) -> Result<(), String> {
    let password = Zeroizing::new(password);
    let path = vault_path(&app)?;
    let epoch = {
        let session = vault.enter()?;
        if session.opened.is_some() {
            return Err("The Vault is already unlocked".into());
        }
        session.epoch
    };
    let snapshot = database::inspect(&path)?;
    let mode = match snapshot.mode() {
        Some(mode) => mode,
        None => Mode::from_options(
            use_account.unwrap_or(Mode::account_supported()),
            require_authentication.unwrap_or(false),
        )?,
    };
    if mode.requires_authentication() {
        crate::os_auth::verify(window).await?;
    }
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<VaultState>();
        let mut session = state.enter()?;
        session.verify_epoch(epoch)?;
        if session.opened.is_some() {
            return Err("The Vault is already unlocked".into());
        }
        session.advance()?;
        session.checked_auto_open = true;
        session.opened = Some(database::Vault::open(
            path, snapshot, &password, create, mode,
        )?);
        Ok(())
    })
    .await
    .map_err(|_| "Vault unlock could not finish")?
}

fn check_reset_confirmation(confirmation: &str) -> Result<(), String> {
    if confirmation != "RESET VAULT" {
        return Err("Type RESET VAULT to confirm permanently resetting the Vault".into());
    }
    Ok(())
}

#[tauri::command]
pub fn reset_vault(
    app: tauri::AppHandle,
    confirmation: String,
    vault: State<'_, VaultState>,
    exports: State<'_, crate::export_review::ReviewExports>,
) -> Result<bool, String> {
    check_reset_confirmation(&confirmation)?;
    let mut session = vault.enter()?;
    session.advance()?;
    let synced = if let Some(opened) = session.opened.as_mut() {
        opened.repo.reset()?;
        true
    } else {
        let opened = database::Vault::reset_locked(vault_path(&app)?)?;
        let synced = opened.bootstrap_synced;
        session.opened = Some(opened);
        synced
    };
    session.checked_auto_open = true;
    exports.invalidate(None)?;
    Ok(synced)
}

#[tauri::command]
pub fn lock_vault(
    vault: State<'_, VaultState>, exports: State<'_, crate::export_review::ReviewExports>,
    documents: State<'_, crate::docx::DocxState>,
) -> Result<(), String> {
    let mut session = vault.enter()?;
    session.advance()?;
    session.checked_auto_open = true;
    session.opened = None;
    drop(session);
    exports.invalidate(None)?;
    documents.clear(None)
}

pub(crate) fn process_document(
    text: &str, approved: &[ReviewedEntity], links: &crate::identity_links::LinkedMentions,
) -> Result<ProcessedRecord, String> {
    let mut identities = TemporaryMappings::default();
    render_processed(text, approved, "anonymize", |entity| {
        if links.separate(entity) {
            identities.allocate(&entity.entity_type, text)
        } else {
            identities.token(links.representative(entity, approved), text)
        }
    })
}

pub(crate) fn push_display_pseudonym(output: &mut String, token: &str) {
    output.push('[');
    output.push_str(token);
    output.push(']');
}

fn make_review_preview(
    source: &str,
    mut record: ProcessedRecord,
) -> Result<crate::export_review::Preview, String> {
    if matches!(record.mode.as_str(), "anonymize" | "pseudonymize") && !record.export_replacements.is_empty() {
        let chars: Vec<char> = source.chars().collect();
        let mut output = String::with_capacity(record.text.len() + record.count * 2);
        let mut cursor = 0;
        for replacement in &mut record.export_replacements {
            let unchanged = chars.get(cursor..replacement.start)
                .ok_or("Reviewed replacements no longer match the source.")?;
            output.extend(unchanged.iter());
            let mut displayed = String::with_capacity(replacement.replacement.len() + 2);
            if record.mode == "anonymize" {
                // Keep anonymous placeholders outside the project restoration token space.
                displayed.push_str("[ANON: ");
                displayed.push_str(&replacement.replacement);
                displayed.push(']');
            } else {
                push_display_pseudonym(&mut displayed, &replacement.replacement);
            }
            output.push_str(&displayed);
            replacement.replacement = displayed;
            cursor = replacement.end;
        }
        output.extend(chars.get(cursor..).ok_or("Reviewed replacements no longer match the source.")?.iter());
        record.text = output;
    }
    let verification = crate::export_review::verify_preview(source, &record)?;
    Ok(crate::export_review::Preview { record, verification })
}

#[tauri::command]
pub fn process_reviewed_text(
    project_id: Option<String>,
    text: String,
    detections: Vec<ReviewedEntity>,
    mode: String,
    operation_id: Option<String>,
    confirmed_identity_links: Option<Vec<String>>,
    pseudonyms: Option<HashMap<String, String>>,
    acknowledge_partial: Option<bool>,
    review_revision: Option<u64>,
    vault: State<'_, VaultState>,
    exports: State<'_, crate::export_review::ReviewExports>,
) -> Result<ProcessedResponse, String> {
    let revision = review_revision.unwrap_or(exports.revision()?);
    let approved = if detections.is_empty() && acknowledge_partial == Some(true) && !text.trim().is_empty() {
        crate::review::validate_spans(&text, detections)?
    } else {
        approved_detections(&text, detections, &mode)?
    };
    let project = scope(&project_id);
    let pseudonyms = pseudonyms.unwrap_or_default();
    if !pseudonyms.is_empty() && (mode != "pseudonymize" || approved.is_empty()) {
        return Err("Custom pseudonyms require accepted occurrences in Pseudonymize.".into());
    }
    let links = crate::identity_links::confirmed_links(
        &text, project, &approved, confirmed_identity_links.as_deref().unwrap_or_default(),
    )?;
    let make_preview = |record| make_review_preview(&text, record);
    let preview = match MappingMode::resolve(&mode)? {
        MappingMode::Document => exports.process(revision, || {
            make_preview(process_document(&text, &approved, &links)?)
        })?,
        MappingMode::Vault => {
            let operation_id = operation_id.as_deref().map(uuid::Uuid::parse_str)
                .transpose().map_err(|_| "Invalid processing request identifier")?;
            vault.write(|opened| exports.process(revision, || {
                if approved.is_empty() {
                    opened.repo.require_project(project)?;
                    make_preview(render_processed(&text, &approved, &mode, |_| unreachable!())?)
                } else {
                    let stored = opened.repo.process_with_pseudonyms(
                        project, text.clone(), approved, operation_id, links, pseudonyms,
                    )?;
                    make_preview(stored.record)
                }
            }))?
        }
    };
    Ok(ProcessedResponse::new(preview.record.clone(), preview.verification.clone()))
}

#[derive(Serialize)]
pub struct RestorationPlan {
    pub(crate) matches: Vec<String>,
    pub(crate) occurrences: Vec<crate::docx::Replacement>,
    unmatched: usize,
    pub(crate) fingerprint: String,
}

pub(crate) fn valid_custom_token(value: &str) -> bool {
    !value.is_empty() && value.chars().count() <= 64
        && !value.starts_with("ANON: ")
        && !value.chars().any(|ch| ch.is_control() || matches!(ch, '[' | ']' | '\u{2028}' | '\u{2029}'))
}

pub(crate) fn allocated_token(value: &str) -> bool {
    value.rsplit_once('_').is_some_and(|(prefix, number)| {
        !prefix.is_empty() && prefix.bytes().all(|c| c.is_ascii_uppercase() || c.is_ascii_digit() || c == b'_')
            && number.len() >= 3 && number.bytes().all(|c| c.is_ascii_digit())
    })
}

fn restore_project_tokens(
    source: &str,
    mappings: &[SavedIdentity],
) -> Result<(ProcessedRecord, usize), String> {
    const MAX_TEXT_BYTES: usize = 500_000;
    static TOKENS: std::sync::LazyLock<regex::Regex> =
        std::sync::LazyLock::new(|| regex::Regex::new(r"\[([^\[\]\r\n]{1,1000})\]").unwrap());

    if source.len() > MAX_TEXT_BYTES {
        return Err("The document exceeds the restoration size limit.".into());
    }
    let mut by_token = HashMap::new();
    for mapping in mappings {
        let original = mapping.original.as_str();
        by_token
            .entry(mapping.pseudonym.as_str())
            .and_modify(|value| {
                if *value != Some(original) {
                    *value = None;
                }
            })
            .or_insert(Some(original));
    }

    let mut output = String::with_capacity(source.len());
    let mut replacements = Vec::new();
    let mut unresolved = 0;
    let mut byte_cursor = 0;
    let mut scalar_cursor = 0;
    for token in TOKENS.captures_iter(source) {
        let whole = token.get(0).expect("complete bracketed token");
        if !allocated_token(&token[1]) && !(valid_custom_token(&token[1]) && by_token.contains_key(&token[1])) {
            continue;
        }
        let Some(Some(original)) = by_token.get(&token[1]).copied() else {
            unresolved += 1;
            continue;
        };
        let prefix = &source[byte_cursor..whole.start()];
        let start = scalar_cursor + prefix.chars().count();
        let end = start + whole.as_str().chars().count();
        output.push_str(prefix);
        output.push_str(original);
        if output.len() > 5_000_000 {
            return Err("Restored text exceeds the export size limit.".into());
        }
        replacements.push(crate::docx::Replacement {
            start,
            end,
            text: whole.as_str().into(),
            replacement: original.into(),
        });
        byte_cursor = whole.end();
        scalar_cursor = end;
    }
    output.push_str(&source[byte_cursor..]);
    if output.len() > 5_000_000 {
        return Err("Restored text exceeds the export size limit.".into());
    }

    Ok((ProcessedRecord {
        id: uuid::Uuid::new_v4().to_string(),
        mode: "restore".into(),
        text: output,
        count: replacements.len(),
        export_replacements: replacements,
    }, unresolved))
}

fn matched_history_document(
    repo: &database::repository::Repository, project: &str, id: &str, text: &str,
) -> Result<Option<ProcessedRecord>, String> {
    let (record, source) = repo.history_document(project, id)?;
    Ok((source.is_some() && record.text == text).then_some(record))
}

fn bind_restoration_plan(
    project: &str, text: &str, mode: &str, history_id: Option<&str>,
    (matches, occurrences, unmatched): (Vec<String>, Vec<crate::docx::Replacement>, usize),
) -> Result<RestorationPlan, String> {
    use sha2::{Digest, Sha256};
    let bytes = serde_json::to_vec(&(project, text, mode, history_id, &matches, &occurrences, unmatched))
        .map_err(|_| "Unable to verify the restoration selection.")?;
    let fingerprint = format!("{:x}", Sha256::digest(bytes));
    Ok(RestorationPlan { matches, occurrences, unmatched, fingerprint })
}

pub(crate) fn restoration_plan(
    repo: &database::repository::Repository, project: &str, text: &str, mode: &str,
    history_id: Option<&str>,
) -> Result<RestorationPlan, String> {
    let data = match mode {
        "mapping" => {
            let (record, unmatched) = restore_project_tokens(text, &repo.mappings(project)?)?;
            (vec![], record.export_replacements, unmatched)
        }
        "exact" => {
            let mut matches = Vec::new();
            let mut occurrences = Vec::new();
            let candidates = match history_id {
                Some(id) => vec![id.to_owned()],
                None => repo.history_index(project)?.into_iter().map(|record| record.id).collect(),
            };
            for id in candidates {
                let Some(document) = matched_history_document(repo, project, &id, text)? else {
                    continue;
                };
                if history_id.is_some() {
                    let (mut source_end, mut output_end) = (0, 0);
                    for item in document.export_replacements {
                        let start = output_end + item.start - source_end;
                        let end = start + item.replacement.chars().count();
                        occurrences.push(crate::docx::Replacement {
                            start, end, text: item.replacement, replacement: item.text,
                        });
                        source_end = item.end;
                        output_end = end;
                    }
                }
                matches.push(id);
            }
            (matches, occurrences, 0)
        }
        _ => return Err("Choose exact or mapping restoration.".into()),
    };
    bind_restoration_plan(project, text, mode, history_id, data)
}

#[tauri::command]
pub async fn inspect_imported_restoration(
    project_id: String, source_id: String, mode: String, history_id: Option<String>,
    app: tauri::AppHandle, sources: State<'_, crate::docx::DocxState>,
) -> Result<RestorationPlan, String> {
    let sources = sources.inner().clone();
    tauri::async_runtime::spawn_blocking(move || {
        let text = sources.imported_text(&source_id)?;
        let vault = app.state::<VaultState>();
        if mode != "exact" || history_id.is_some() {
            return vault.read(|opened| {
                restoration_plan(&opened.repo, &project_id, &text, &mode, history_id.as_deref())
            });
        }
        let exports = app.state::<crate::export_review::ReviewExports>();
        let revision = exports.revision()?;
        let (epoch, candidates) = {
            let session = vault.enter()?;
            let opened = session.opened.as_ref().ok_or("Unlock the Vault first")?;
            (session.epoch, opened.repo.history_index(&project_id)?)
        };
        let check_revision = || {
            if exports.revision()? != revision {
                return Err("Restoration search cancelled.".to_string());
            }
            Ok(())
        };
        let mut matches = Vec::new();
        for candidate in candidates {
            check_revision()?;
            let session = vault.enter()?;
            session.verify_epoch(epoch)?;
            let opened = session.opened.as_ref().ok_or("Unlock the Vault first")?;
            if matched_history_document(&opened.repo, &project_id, &candidate.id, &text)?.is_some() {
                matches.push(candidate.id);
            }
        }
        check_revision()?;
        vault.enter()?.verify_epoch(epoch)?;
        bind_restoration_plan(&project_id, &text, &mode, None, (matches, vec![], 0))
    }).await.map_err(|_| "Restoration matching stopped unexpectedly.".to_string())?
}

#[tauri::command]
pub fn restore_imported_project_text(
    project_id: String, source_id: String, mode: String, history_id: Option<String>,
    fingerprint: String, selected: Vec<usize>, review_revision: u64,
    vault: State<'_, VaultState>, sources: State<'_, crate::docx::DocxState>,
    exports: State<'_, crate::export_review::ReviewExports>,
) -> Result<ProcessedResponse, String> {
    let text = sources.imported_text(&source_id)?;
    vault.read(|opened| {
        let plan = restoration_plan(&opened.repo, &project_id, &text, &mode, history_id.as_deref())?;
        let record = apply_restoration(&text, plan, &fingerprint, selected)?;
        let preview = exports.process(review_revision, || make_review_preview(&text, record))?;
        Ok(ProcessedResponse::new(preview.record.clone(), preview.verification.clone()))
    })
}

pub(crate) fn apply_restoration(
    text: &str, plan: RestorationPlan, fingerprint: &str, selected: Vec<usize>,
) -> Result<ProcessedRecord, String> {
    let selected = selected.into_iter().collect::<std::collections::BTreeSet<_>>();
    let changed = || "Restoration changed. Review the matching occurrences again.".to_string();
    if plan.fingerprint != fingerprint || selected.is_empty()
        || selected.last().is_some_and(|index| *index >= plan.occurrences.len()) {
        return Err(changed());
    }
    let chars: Vec<_> = text.chars().collect();
    let mut output = String::new();
    let mut cursor = 0;
    let mut replacements = Vec::with_capacity(selected.len());
    for (index, item) in plan.occurrences.into_iter().enumerate() {
        if !selected.contains(&index) { continue; }
        if !(cursor <= item.start && item.start < item.end && item.end <= chars.len())
            || !chars[item.start..item.end].iter().copied().eq(item.text.chars()) {
            return Err(changed());
        }
        output.extend(chars[cursor..item.start].iter());
        output.push_str(&item.replacement);
        if output.len() > 5_000_000 {
            return Err("Restored text exceeds the export size limit.".into());
        }
        cursor = item.end;
        replacements.push(item);
    }
    output.extend(chars[cursor..].iter());
    if output.len() > 5_000_000 { return Err("Restored text exceeds the export size limit.".into()); }
    Ok(ProcessedRecord {
        id: uuid::Uuid::new_v4().to_string(), mode: "restore".into(),
        count: replacements.len(), text: output, export_replacements: replacements,
    })
}

fn scope(project: &Option<String>) -> &str {
    project.as_deref().unwrap_or("default")
}

#[tauri::command]
pub fn list_vault_records(
    project_id: Option<String>, vault: State<'_, VaultState>,
) -> Result<Vec<database::repository::HistoryEntry>, String> {
    vault.read(|opened| opened.repo.history_index(scope(&project_id)))
}

#[tauri::command]
pub fn read_vault_record(
    project_id: String, id: String, vault: State<'_, VaultState>,
) -> Result<ProcessedRecord, String> {
    vault.read(|opened| opened.repo.history_document(&project_id, &id).map(|(record, _)| record))
}

#[tauri::command]
pub fn list_saved_identities(
    project_id: Option<String>,
    vault: State<'_, VaultState>,
) -> Result<Vec<SavedIdentity>, String> {
    vault.read(|opened| opened.repo.mappings(scope(&project_id)))
}

#[tauri::command]
pub fn save_identity(
    project_id: Option<String>,
    original: String,
    entity_type: String,
    vault: State<'_, VaultState>,
) -> Result<SavedIdentity, String> {
    vault.write(|opened| {
        opened
            .repo
            .save_mapping(scope(&project_id), &entity_type, &original)
    })
}

#[tauri::command]
pub fn delete_saved_identity(
    project_id: Option<String>,
    id: String,
    vault: State<'_, VaultState>,
) -> Result<(), String> {
    vault.write(|opened| opened.repo.delete_mapping(scope(&project_id), &id))
}

#[derive(Serialize)]
pub struct VaultMatches {
    pub(crate) matches: Vec<ReviewedEntity>,
    pub(crate) ambiguous: usize,
}

pub(crate) fn find_matches(
    identities: impl IntoIterator<Item = SavedIdentity>, text: &str, categories: Option<&[String]>,
) -> Result<VaultMatches, String> {
    use aho_corasick::AhoCorasick;
    use std::collections::{BTreeMap, BTreeSet};
    use unicode_segmentation::UnicodeSegmentation;
    static WORD: std::sync::LazyLock<regex::Regex> =
        std::sync::LazyLock::new(|| regex::Regex::new(r"[\p{L}\p{N}\p{M}_]").unwrap());
    if text.len() > 500_000 {
        return Err("Text exceeds the 500,000-byte limit".into());
    }
    let mut values = BTreeMap::<String, BTreeSet<String>>::new();
    let mut pattern_bytes = 0;
    for identity in identities {
        if identity.original.is_empty() || categories.is_some_and(|enabled| !enabled.contains(&identity.entity_type)) {
            continue;
        }
        pattern_bytes += identity.original.len();
        if pattern_bytes > 4_000_000 {
            return Err("Too many Vault identities to match together. Select fewer categories.".into());
        }
        values.entry(identity.original).or_default().insert(identity.entity_type);
    }
    let mut result = VaultMatches { matches: Vec::new(), ambiguous: 0 };
    if values.is_empty() {
        return Ok(result);
    }
    let (patterns, types): (Vec<_>, Vec<_>) = values.into_iter().unzip();
    let matcher = AhoCorasick::new(patterns).map_err(|_| "Unable to match saved identities.")?;
    let word = |character: char| WORD.is_match(character.encode_utf8(&mut [0; 4]));
    let mut grapheme_boundaries = vec![false; text.len() + 1];
    for (start, _) in text.grapheme_indices(true) { grapheme_boundaries[start] = true; }
    grapheme_boundaries[text.len()] = true;
    let mut candidates = Vec::new();
    for (index, hit) in matcher.find_overlapping_iter(text).enumerate() {
        if index >= 200_000 || candidates.len() >= 20_000 {
            return Err("Too many Vault matches. Split the document and try again.".into());
        }
        if !grapheme_boundaries[hit.start()] || !grapheme_boundaries[hit.end()] {
            continue;
        }
        if text[..hit.start()].chars().next_back().is_some_and(word)
            || text[hit.end()..].chars().next().is_some_and(word)
        {
            continue;
        }
        candidates.push(hit);
    }
    candidates.sort_unstable_by_key(|hit| (hit.start(), std::cmp::Reverse(hit.end())));
    let offsets: Vec<_> = text.char_indices().map(|(index, _)| index).chain([text.len()]).collect();
    let mut end = 0;
    for hit in candidates {
        if hit.start() < end { continue; }
        end = hit.end();
        let categories = &types[hit.pattern().as_usize()];
        if categories.len() != 1 {
            result.ambiguous += 1;
            continue;
        }
        let (Ok(start), Ok(end)) = (offsets.binary_search(&hit.start()), offsets.binary_search(&hit.end())) else {
            return Err("Unable to locate a Vault match in the document.".into());
        };
        result.matches.push(ReviewedEntity {
            id: uuid::Uuid::new_v4().to_string(),
            entity_type: categories.first().cloned().unwrap_or_default(),
            text: text[hit.start()..hit.end()].into(),
            start, end,
        });
    }
    Ok(result)
}

#[tauri::command]
pub fn find_saved_identity(
    project_id: Option<String>, id: String, text: String, vault: State<'_, VaultState>,
) -> Result<Vec<ReviewedEntity>, String> {
    let identity = vault.read(|opened| opened.repo.mapping(scope(&project_id), &id))?;
    Ok(find_matches([identity], &text, None)?.matches)
}

#[tauri::command]
pub async fn find_vault_matches(
    project_id: String, text: String, categories: Vec<String>, app: tauri::AppHandle,
) -> Result<VaultMatches, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let vault = app.state::<VaultState>();
        let (epoch, identities) = {
            let session = vault.enter()?;
            let opened = session.opened.as_ref().ok_or("Unlock the Vault first")?;
            (session.epoch, opened.repo.mappings(&project_id)?)
        };
        let matches = find_matches(identities, &text, Some(&categories))?;
        let session = vault.enter()?;
        session.verify_epoch(epoch)?;
        session.opened.as_ref().ok_or("Unlock the Vault first")?.repo.require_project(&project_id)?;
        Ok(matches)
    }).await.map_err(|_| "Vault matching stopped unexpectedly.".to_string())?
}

#[tauri::command]
pub fn restore_vault_record(
    project_id: Option<String>,
    id: String,
    vault: State<'_, VaultState>,
) -> Result<String, String> {
    vault.read(|opened| opened.repo.restore(scope(&project_id), &id))
}

#[tauri::command]
pub(crate) fn list_vault_occurrences(
    project_id: Option<String>,
    id: String,
    start: usize,
    vault: State<'_, VaultState>,
) -> Result<database::occurrences::OccurrencePage, String> {
    vault.read(|opened| opened.repo.occurrences(scope(&project_id), &id, start))
}

#[tauri::command]
pub(crate) fn preview_vault_restoration(
    project_id: Option<String>,
    id: String,
    occurrences: Vec<usize>,
    vault: State<'_, VaultState>,
) -> Result<String, String> {
    vault.read(|opened| opened.repo.preview_restoration(scope(&project_id), &id, occurrences))
}

#[tauri::command]
pub fn delete_vault_record(
    project_id: Option<String>,
    id: String,
    vault: State<'_, VaultState>,
) -> Result<(), String> {
    vault.write(|opened| opened.repo.delete_record(scope(&project_id), &id))
}

#[tauri::command]
pub fn clear_vault_records(
    project_id: Option<String>,
    vault: State<'_, VaultState>,
) -> Result<(), String> {
    vault.write(|opened| opened.repo.clear_history(scope(&project_id)))
}

pub(crate) fn render_fresh_document(text: &str, format: &str) -> Result<Vec<u8>, String> {
    use base64::Engine;
    let action = if format == "pdf" { "export_pdf" } else { "export_fresh_docx" };
    let request = serde_json::json!({"action": action, "text": text});
    let response = crate::process::run(crate::engine_command()?, &request,
        31_000_000, 96_000_000, std::time::Duration::from_secs(90))?;
    if let Some(error) = response.get("error") {
        return Err(error["message"].as_str().unwrap_or("The processed document could not be rendered.").into());
    }
    let output = base64::engine::general_purpose::STANDARD.decode(
        response[format].as_str().ok_or("Missing document export output")?
    ).map_err(|_| "Invalid document export output")?;
    let magic: &[u8] = if format == "pdf" { b"%PDF-" } else { b"PK\x03\x04" };
    if !output.starts_with(magic) {
        return Err("The output format could not be verified.".into());
    }
    Ok(output)
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SaveOutcome {
    Cancelled,
    Saved,
    SavedOpenFailed,
    SavedSyncFailed,
}

pub(crate) fn save_output(
    path: &std::path::Path, bytes: &[u8], source: &crate::docx::DocxState,
    authorize: impl FnOnce(tempfile::NamedTempFile) -> Result<SaveOutcome, String>,
) -> Result<SaveOutcome, String> {
    use std::io::Write;
    source.ensure_destination(path)?;
    let mut pending =
        tempfile::NamedTempFile::new_in(path.parent().ok_or("Invalid output folder")?)
            .map_err(|_| "Unable to create the output file")?;
    pending.write_all(bytes).and_then(|_| pending.as_file().sync_all())
        .map_err(|_| "Unable to save the output file")?;
    source.ensure_destination(path)?;
    authorize(pending)
}

pub(crate) fn publish_output(
    pending: tempfile::NamedTempFile, path: &std::path::Path,
) -> Result<SaveOutcome, String> {
    #[cfg(all(test, target_os = "linux"))]
    crate::foundation_tests::crash_checkpoint("export-pre-rename");
    pending.persist(path).map_err(|failure| {
        #[cfg(windows)]
        if matches!(failure.error.raw_os_error(), Some(5 | 32 | 33)) {
            return "Windows could not replace this file. Close it in other applications, check write permissions or save under a different name.";
        }
        let _ = failure;
        "Unable to replace the output file"
    })?;
    #[cfg(all(test, target_os = "linux"))]
    crate::foundation_tests::crash_checkpoint("export-post-rename");
    #[cfg(unix)]
    if std::fs::File::open(path.parent().ok_or("Invalid output folder")?)
        .and_then(|directory| directory.sync_all()).is_err()
    {
        return Ok(SaveOutcome::SavedSyncFailed);
    }
    Ok(SaveOutcome::Saved)
}

pub(crate) fn output_path(file: tauri_plugin_dialog::FilePath, extension: &str) -> Result<std::path::PathBuf, String> {
    let path = file.into_path().map_err(|_| "Choose a local output file")?;
    if path.extension().and_then(std::ffi::OsStr::to_str)
        .is_none_or(|value| !value.eq_ignore_ascii_case(extension))
    {
        return Err(format!("Choose a filename ending in .{extension}."));
    }
    Ok(path)
}

pub(crate) fn finish_save(
    outcome: SaveOutcome, path: &std::path::Path, open_after_save: bool,
) -> SaveOutcome {
    if outcome == SaveOutcome::Saved && open_after_save && !open_saved_copy(path) {
        SaveOutcome::SavedOpenFailed
    } else {
        outcome
    }
}

#[cfg(windows)]
fn open_saved_copy(path: &std::path::Path) -> bool {
    use std::os::windows::ffi::OsStrExt;
    use windows_sys::Win32::UI::Shell::ShellExecuteW;
    use windows_sys::Win32::UI::WindowsAndMessaging::SW_SHOWNORMAL;
    if !path.is_absolute() {
        return false;
    }
    let mut file: Vec<u16> = path.as_os_str().encode_wide().collect();
    if file.contains(&0) {
        return false;
    }
    file.push(0);
    // Pass the chosen document as a file, without shell command-string parsing.
    let status = unsafe {
        ShellExecuteW(std::ptr::null_mut(), std::ptr::null(), file.as_ptr(),
            std::ptr::null(), std::ptr::null(), SW_SHOWNORMAL)
    };
    status as isize > 32
}

#[cfg(not(windows))]
fn open_saved_copy(path: &std::path::Path) -> bool {
    if !path.is_absolute() {
        return false;
    }
    let opener = match std::env::consts::OS {
        "linux" => "xdg-open",
        "macos" => "open",
        _ => return false,
    };
    let Ok(mut child) = std::process::Command::new(opener).arg(path)
        .stdin(std::process::Stdio::null())
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null())
        .spawn() else { return false };
    // Some desktop launchers stay alive with the viewer. Bound the wait
    // while still checking failures reported during launch.
    let deadline = std::time::Instant::now() + std::time::Duration::from_millis(750);
    loop {
        match child.try_wait() {
            Ok(Some(status)) => {
                return status.success();
            }
            Ok(None) if std::time::Instant::now() < deadline => {
                std::thread::sleep(std::time::Duration::from_millis(25));
            }
            result => {
                std::thread::spawn(move || { let _ = child.wait(); });
                return result.is_ok();
            }
        }
    }
}

pub(crate) fn confirm_export(
    app: &tauri::AppHandle,
    mode: &str,
    count: usize,
    report: Option<&crate::export_review::Verification>,
    french: bool,
) -> bool {
    use tauri_plugin_dialog::{MessageDialogButtons, MessageDialogKind};
    let message = match report {
        _ if mode == "restore" => if french {
            "Cette copie contient des informations originales identifiantes. Continuer ?".into()
        } else {
            "This copy contains restored identifying information. Continue?".into()
        },
        None => if french {
            "Impossible de vérifier les valeurs restantes pour cet ancien document. Continuer ?".into()
        } else {
            "Residual verification is unavailable for this older record. Continue?".into()
        },
        Some(_) if count == 0 => if french {
            "Aucun remplacement. Enregistrer le texte inchangé ?".into()
        } else {
            "No replacements were made. Save unchanged text?".into()
        },
        Some(report) if report.needs_confirmation() => {
            let locations = report.sample.join("\n");
            if french {
                format!("Correspondances exactes dans le texte inchangé : {}, dont {} nombres courts à vérifier en contexte. Correspondances dans les pseudonymes : {}. Variante possible : {}. Recherche limitée : {}.\n\nExemples et positions UTF-8 :\n{}\n\nContinuer ?", report.exact, report.ambiguous_numeric, report.token_matches, if report.variant_advisory { "oui" } else { "non" }, if report.limited { "oui" } else { "non" }, locations)
            } else {
                format!("Exact matches in unchanged text: {}, including {} short numbers to check in context. Matches in pseudonyms: {}. Possible normalized variant: {}. Search limited: {}.\n\nExamples and UTF-8 positions:\n{}\n\nContinue?", report.exact, report.ambiguous_numeric, report.token_matches, report.variant_advisory, report.limited, locations)
            }
        },
        Some(_) => return true,
    };
    app.dialog().message(message)
        .title(if french { "Vérification de la copie" } else { "Review this copy" })
        .kind(MessageDialogKind::Warning).buttons(MessageDialogButtons::YesNo).blocking_show()
}

#[tauri::command]
pub async fn export_processed_text(
    app: tauri::AppHandle,
    record_id: String,
    history_project: Option<String>,
    format: Option<String>,
    interface_language: Option<String>,
    open_after_save: Option<bool>,
) -> Result<SaveOutcome, String> {
    let format = format.unwrap_or_else(|| "txt".into());
    if record_id.len() > 128 || !matches!(format.as_str(), "txt" | "pdf" | "docx") {
        return Err("Choose a processed record and TXT, PDF or DOCX export.".into());
    }
    tauri::async_runtime::spawn_blocking(move || {
        let exports = app.state::<crate::export_review::ReviewExports>();
        let vault = app.state::<VaultState>();
        let source = app.state::<crate::docx::DocxState>();
        let revision = exports.revision()?;
        let french = interface_language.as_deref() == Some("fr");
        let (text, history_epoch) = if let Some(project) = &history_project {
            let (record, report, epoch) = {
                let session = vault.enter()?;
                let (record, report) = session.opened.as_ref().ok_or("Unlock the Vault first")?
                    .repo.history_export(project, &record_id)?;
                (record, report, session.epoch)
            };
            if !confirm_export(&app, "pseudonymize", 1, report.as_ref(), french) {
                return Ok(SaveOutcome::Cancelled);
            }
            (record, Some(epoch))
        } else {
            let preview = exports.preview(&record_id)?;
            if !confirm_export(&app, &preview.record.mode, preview.record.count, Some(&preview.verification), french) {
                return Ok(SaveOutcome::Cancelled);
            }
            (preview.record.text.clone(), None)
        };
        if text.len() > 5_000_000 {
            return Err("Processed text exceeds the export size limit.".into());
        }
        // A preview and save of the current fresh PDF share the exact bytes.
        // Vault history remains independently authorized and uncached.
        let cached;
        let rendered;
        let bytes: &[u8] = if format == "pdf" && history_epoch.is_none() {
            cached = crate::docx::fresh_pdf(&exports, &record_id)?;
            cached.bytes.as_slice()
        } else if format == "txt" {
            text.as_bytes()
        } else {
            rendered = Zeroizing::new(render_fresh_document(&text, &format)?);
            rendered.as_slice()
        };
        let Some(file) = app.dialog().file().add_filter(&format.to_uppercase(), &[format.as_str()])
            .set_file_name(format!("veil-processed.{format}")).blocking_save_file()
        else {
            return Ok(SaveOutcome::Cancelled);
        };
        let path = output_path(file, &format)?;
        let outcome = save_output(&path, bytes, &source, |pending| {
            if let Some((epoch, project)) = history_epoch.zip(history_project.as_deref()) {
                let session = vault.enter()?;
                if session.epoch != epoch {
                    return Err("The Vault session changed. Select the record again.".into());
                }
                session.opened.as_ref().ok_or("Unlock the Vault first")?.repo.record(project, &record_id)?;
                exports.while_revision(revision, || publish_output(pending, &path))
            } else {
                exports.while_current(&record_id, || publish_output(pending, &path))
            }
        })?;
        Ok(finish_save(outcome, &path, open_after_save == Some(true)))
    })
    .await
    .map_err(|_| "The export task stopped unexpectedly".to_string())?
}

#[cfg(test)]
mod tests {
    #[cfg(windows)]
    #[test]
    fn windows_locked_destination_preserves_prior_bytes_and_allows_retry() {
        use std::os::windows::fs::OpenOptionsExt;
        let folder = tempfile::tempdir().unwrap();
        let path = folder.path().join("Veil été تجربة.txt");
        std::fs::write(&path, b"prior").unwrap();
        let state = crate::docx::DocxState::default();
        let save = || super::save_output(&path, b"new", &state,
            |pending| super::publish_output(pending, &path));
        let held = std::fs::OpenOptions::new().read(true).share_mode(1).open(&path).unwrap();
        assert!(save().unwrap_err().contains("Close it"));
        assert_eq!(std::fs::read(&path).unwrap(), b"prior");
        assert_eq!(std::fs::read_dir(folder.path()).unwrap().count(), 1);
        drop(held);
        assert_eq!(save().unwrap(), super::SaveOutcome::Saved);
        assert_eq!(std::fs::read(&path).unwrap(), b"new");
    }

    #[test]
    fn export_outcomes_preserve_success_even_when_open_fails() {
        use super::{SaveOutcome, finish_save};
        let path = std::path::Path::new("relative-fixture.txt");
        assert_eq!(finish_save(SaveOutcome::Saved, path, false), SaveOutcome::Saved);
        assert_eq!(finish_save(SaveOutcome::Saved, path, true), SaveOutcome::SavedOpenFailed);
        assert_eq!(finish_save(SaveOutcome::SavedSyncFailed, path, true), SaveOutcome::SavedSyncFailed);
        assert_eq!(finish_save(SaveOutcome::Cancelled, path, true), SaveOutcome::Cancelled);
    }

    #[test]
    fn restores_complete_project_tokens_once_with_scalar_offsets() {
        let mapping = |id: &str, pseudonym: &str, original: &str| super::SavedIdentity {
            id: id.into(),
            entity_type: "PERSON".into(),
            original: original.into(),
            pseudonym: pseudonym.into(),
        };
        let source = "🧪 [PERSON_001], [PERSON_001]; [SHARED], [UNKNOWN] and PERSON_001.";
        let mappings = [
            mapping("1", "PERSON_001", "Maya [UNKNOWN]"),
            mapping("2", "SHARED", "One"),
            mapping("3", "SHARED", "Two"),
        ];
        let (restored, unresolved) = super::restore_project_tokens(source, &mappings).unwrap();
        assert_eq!(restored.text,
            "🧪 Maya [UNKNOWN], Maya [UNKNOWN]; [SHARED], [UNKNOWN] and PERSON_001.");
        assert_eq!(restored.count, 2);
        assert_eq!(unresolved, 1);
        assert_eq!(restored.export_replacements[0].start, 2);
        super::make_review_preview(source, restored).unwrap();
    }

    #[test]
    fn preview_brackets_pseudonyms_without_changing_the_stored_record() {
        let source = "🧭 Mira and BLUE";
        let entity = crate::review::ReviewedEntity {
            id: "1".into(), entity_type: "PERSON".into(), text: "Mira".into(), start: 2, end: 6,
        };
        let raw = super::render_processed(source, &[entity], "pseudonymize", |_| Ok("BLUE".into())).unwrap();
        let preview = super::make_review_preview(source, raw.clone()).unwrap();
        assert_eq!(raw.text, "🧭 BLUE and BLUE");
        assert_eq!(raw.export_replacements[0].replacement, "BLUE");
        assert_eq!(preview.record.text, "🧭 [BLUE] and BLUE");
        assert_eq!(preview.record.export_replacements[0].replacement, "[BLUE]");
    }

    #[test]
    fn preview_brackets_anonymized_occurrences_only() {
        let raw = super::render_processed("Maya and PERSON_001", &[entity("1", "Maya", 0)],
            "anonymize", |_| Ok("PERSON_001".into())).unwrap();
        let preview = super::make_review_preview("Maya and PERSON_001", raw).unwrap();
        assert_eq!(preview.record.text, "[ANON: PERSON_001] and PERSON_001");
        assert_eq!(preview.record.export_replacements[0].replacement, "[ANON: PERSON_001]");
    }

    use super::*;

    fn entity(id: &str, value: &str, start: usize) -> ReviewedEntity {
        ReviewedEntity {
            id: id.into(),
            entity_type: "PERSON".into(),
            text: value.into(),
            start,
            end: start + value.chars().count(),
        }
    }

    #[test]
    fn processing_returns_exact_transient_replacements_in_both_modes() {
        for mode in ["anonymize", "pseudonymize"] {
            let mut vault = SessionVault::default();
            let record = vault.process(
                "😀 John met John".into(), vec![entity("second", "John", 11)], mode,
            ).unwrap();
            let verification = crate::export_review::verify_preview("😀 John met John", &record).unwrap();
            let response = ProcessedResponse::new(record, verification);
            assert_eq!(response.replacements.len(), 1);
            assert_eq!(response.replacements[0].start, 11);
            assert_eq!(response.replacements[0].text, "John");
            assert_eq!(response.replacements[0].replacement, "PERSON_001");
            assert_eq!(response.record.text, "😀 John met PERSON_001");
            if mode == "pseudonymize" {
                assert!(vault.records[0].public.export_replacements.is_empty());
            }
        }
    }

    #[test]
    fn anonymization_replaces_only_reviewed_spans_without_saving_history() {
        let mut vault = SessionVault::default();
        let result = vault
            .process(
                "John met Jane".into(),
                vec![entity("1", "John", 0)],
                "anonymize",
            )
            .unwrap();
        assert_eq!(result.text, "PERSON_001 met Jane");
        assert!(vault.restore(&result.id).is_err());
        assert!(vault.pseudonyms.is_empty());
        assert!(vault.records.is_empty());
    }

    #[test]
    fn numeric_formatting_variants_share_document_local_tokens() {
        let values = [
            ("+١ ٢٠٢ ٥٥٥ ٠١٤٨", "PHONE_NUMBER"),
            ("+1 (202) 555-0148", "PHONE_NUMBER"),
            ("202-555-0148", "PHONE_NUMBER"),
            ("4111 1111 1111 1111", "CREDIT_CARD"),
            ("４１１１‑１１１１‑１１１１‑１１１１", "CREDIT_CARD"),
        ];
        let mut source = "🧭 ".to_string();
        let mut spans = Vec::new();
        for (index, (value, code)) in values.into_iter().enumerate() {
            spans.push(ReviewedEntity {
                entity_type: code.into(),
                ..entity(&index.to_string(), value, source.chars().count())
            });
            source.push_str(value);
            source.push(';');
        }
        let mut vault = SessionVault::default();
        let result = vault.process(source, spans, "anonymize").unwrap();
        assert_eq!(result.text, "🧭 PHONE_001;PHONE_001;PHONE_002;CARD_001;CARD_001;");
        assert!(vault.records.is_empty());
        assert!(vault.pseudonyms.is_empty());
    }

    #[test]
    fn custom_categories_use_document_tokens_and_can_be_restored_from_the_vault() {
        let source = "α Ω-123 met Ω-123";
        let spans = vec![
            ReviewedEntity {
                entity_type: "CUSTOM_CASE_TAG".into(),
                ..entity("custom-1", "Ω-123", 2)
            },
            ReviewedEntity {
                entity_type: "CUSTOM_CASE_TAG".into(),
                ..entity("custom-2", "Ω-123", 12)
            },
        ];
        let mut vault = SessionVault::default();
        let record = vault.process(source.into(), spans.clone(), "anonymize").unwrap();
        assert_eq!(record.text, "α CUSTOM_CASE_TAG_001 met CUSTOM_CASE_TAG_001");
        assert!(vault.records.is_empty());
        assert!(vault.pseudonyms.is_empty());
        let saved = vault.process(source.into(), spans, "pseudonymize").unwrap();
        assert_eq!(saved.text, record.text);
        assert_eq!(vault.restore(&saved.id).unwrap(), source);
        assert_eq!(vault.pseudonyms.len(), 1);
    }

    #[test]
    fn anonymization_reuses_document_tokens_for_all_categories() {
        let mut vault = SessionVault::default();
        for (category, label) in [
            ("PERSON", "PERSON"),
            ("EMAIL_ADDRESS", "EMAIL"),
            ("PHONE_NUMBER", "PHONE"),
            ("LOCATION", "LOCATION"),
            ("ORGANIZATION", "ORG"),
            ("STREET_ADDRESS", "ADDRESS"),
            ("POSTAL_CODE", "POSTCODE"),
            ("DATE_TIME", "DATE"),
            ("CREDIT_CARD", "CARD"),
            ("IBAN_CODE", "IBAN"),
            ("IP_ADDRESS", "IP"),
            ("URL", "URL"),
            ("ID_NUMBER", "ID"),
            ("INDIRECT_IDENTIFIER", "DETAIL"),
        ] {
            let mut first = entity("1", "John", 0);
            first.entity_type = category.into();
            let mut second = entity("2", "John", 9);
            second.entity_type = category.into();
            let result = vault
                .process("John met John".into(), vec![first, second], "anonymize")
                .unwrap();
            assert_eq!(result.text, format!("{label}_001 met {label}_001"));
        }
        assert!(vault.records.is_empty());
        assert!(vault.pseudonyms.is_empty());
    }

    #[test]
    fn anonymization_distinguishes_people_and_resets_between_documents() {
        let mut vault = SessionVault::default();
        let result = vault
            .process(
                "John met John and Hiba".into(),
                vec![
                    entity("1", "John", 0),
                    entity("2", "John", 9),
                    entity("3", "Hiba", 18),
                ],
                "anonymize",
            )
            .unwrap();
        assert_eq!(result.text, "PERSON_001 met PERSON_001 and PERSON_002");
        let next = vault
            .process("Hiba".into(), vec![entity("1", "Hiba", 0)], "anonymize")
            .unwrap();
        assert_eq!(next.text, "PERSON_001");
        assert!(vault.pseudonyms.is_empty());
    }

    #[test]
    fn anonymization_leaves_existing_full_vault_unchanged() {
        let mut vault = SessionVault::default();
        let saved = vault
            .process("John".into(), vec![entity("1", "John", 0)], "pseudonymize")
            .unwrap();
        vault.records = vec![vault.records[0].clone(); 100];
        let before = serde_json::to_value(&vault).unwrap();
        let output = vault
            .process("John".into(), vec![entity("1", "John", 0)], "anonymize")
            .unwrap();
        assert_eq!(output.text, "PERSON_001");
        assert_eq!(serde_json::to_value(&vault).unwrap(), before);
        assert!(vault.restore(&output.id).is_err());
        assert_eq!(vault.restore(&saved.id).unwrap(), "John");
    }

    #[test]
    fn repeats_share_a_pseudonym_across_documents_and_restore_exactly() {
        let mut vault = SessionVault::default();
        let original = "John met John";
        let result = vault
            .process(
                original.into(),
                vec![entity("1", "John", 0), entity("2", "John", 9)],
                "pseudonymize",
            )
            .unwrap();
        let parts: Vec<_> = result.text.split(" met ").collect();
        assert_eq!(parts[0], parts[1]);
        assert!(!result.text.contains("John"));
        let other = vault
            .process("John".into(), vec![entity("1", "John", 0)], "pseudonymize")
            .unwrap();
        assert_eq!(other.text, parts[0]);
        assert_eq!(vault.restore(&result.id).unwrap(), original);
    }

    #[test]
    fn unicode_and_adjacent_spans_preserve_positions() {
        let mut vault = SessionVault::default();
        let result = vault
            .process(
                "😀عليZoë!".into(),
                vec![entity("2", "Zoë", 4), entity("1", "علي", 1)],
                "anonymize",
            )
            .unwrap();
        assert_eq!(result.text, "😀PERSON_001PERSON_002!");
    }

    #[test]
    fn invalid_overlap_stale_empty_and_mode_requests_do_not_change_vault() {
        let mut vault = SessionVault::default();
        assert!(
            vault
                .process(
                    "John".into(),
                    vec![entity("1", "John", 0), entity("2", "ohn", 1)],
                    "pseudonymize"
                )
                .is_err()
        );
        assert!(
            vault
                .process("Jane".into(), vec![entity("1", "John", 0)], "pseudonymize")
                .is_err()
        );
        assert!(
            vault
                .process("John".into(), vec![], "pseudonymize")
                .is_err()
        );
        assert!(
            vault
                .process("John".into(), vec![entity("1", "John", 0)], "invalid")
                .is_err()
        );
        assert!(vault.records.is_empty());
        assert!(vault.pseudonyms.is_empty());
    }

    #[test]
    fn categories_and_distinct_people_receive_distinct_tokens() {
        let mut vault = SessionVault::default();
        let john = vault
            .process("John".into(), vec![entity("1", "John", 0)], "pseudonymize")
            .unwrap();
        let jane = vault
            .process("Jane".into(), vec![entity("1", "Jane", 0)], "pseudonymize")
            .unwrap();
        let mut organization = entity("1", "John", 0);
        organization.entity_type = "ORGANIZATION".into();
        let company = vault
            .process("John".into(), vec![organization], "pseudonymize")
            .unwrap();
        assert_ne!(john.text, jane.text);
        assert_ne!(john.text, company.text);
    }

    #[test]
    fn missing_record_and_clear_session_cannot_restore() {
        let mut vault = SessionVault::default();
        let result = vault
            .process("John".into(), vec![entity("1", "John", 0)], "pseudonymize")
            .unwrap();
        assert!(vault.restore("unknown").is_err());
        vault = SessionVault::default();
        assert!(vault.restore(&result.id).is_err());
        assert!(vault.pseudonyms.is_empty());
    }
}

#[cfg(test)]
mod integration_tests {
    use super::*;

    #[test]
    #[ignore = "requires the local Python engine and English model"]
    fn detect_review_process_and_restore_flow() {
        let original = "😀 Send to mira@example.com or copy mira@example.com.";
        let detected = crate::detect_default(original.into(), vec!["EMAIL_ADDRESS".into()]).unwrap();
        let hits = detected["detections"].as_array().unwrap();
        assert_eq!(hits.len(), 2);
        let reviewed: Vec<ReviewedEntity> = hits
            .iter()
            .enumerate()
            .map(|(index, hit)| {
                let mut value = hit.clone();
                value["id"] = format!("detection-{index}").into();
                serde_json::from_value(value).unwrap()
            })
            .collect();

        let mut vault = SessionVault::default();
        // Simulate rejecting the first detection and accepting the second.
        let anonymous = vault
            .process(original.into(), vec![reviewed[1].clone()], "anonymize")
            .unwrap();
        assert_eq!(
            anonymous.text,
            "😀 Send to mira@example.com or copy EMAIL_001."
        );
        assert!(vault.restore(&anonymous.id).is_err());
        let pseudo = vault
            .process(original.into(), reviewed, "pseudonymize")
            .unwrap();
        assert!(!pseudo.text.contains("mira@example.com"));
        assert_eq!(vault.restore(&pseudo.id).unwrap(), original);
        assert_eq!(vault.pseudonyms.len(), 1);
    }
}

#[tauri::command]
pub async fn set_vault_protection(
    app: tauri::AppHandle,
    window: tauri::Window,
    use_account: bool,
    require_authentication: Option<bool>,
    password: String,
    retire_previous: Option<bool>,
    vault: State<'_, VaultState>,
) -> Result<(), String> {
    let password = Zeroizing::new(password);
    let mode = Mode::from_options(use_account, require_authentication.unwrap_or(false))?;
    let (epoch, old_mode) = {
        let session = vault.enter()?;
        (
            session.epoch,
            session
                .opened
                .as_ref()
                .ok_or("Unlock the Vault before changing its protection")?
                .mode(),
        )
    };
    if mode.requires_authentication() || old_mode.requires_authentication() {
        crate::os_auth::verify(window).await?;
    }
    tauri::async_runtime::spawn_blocking(move || {
        let state = app.state::<VaultState>();
        let mut session = state.enter()?;
        session.verify_epoch(epoch)?;
        session.advance()?;
        session
            .opened
            .as_mut()
            .ok_or("Unlock the Vault before changing its protection")?
            .update_protection(mode, &password, retire_previous.unwrap_or(false))
    })
    .await
    .map_err(|_| "Unable to finish changing Vault protection")?
}

#[derive(Clone, Serialize, Deserialize)]
pub struct DetectionRule {
    pub phrase: String,
    pub entity_type: String,
}

pub(crate) fn validate_rules(rules: &[DetectionRule]) -> Result<(), String> {
    if rules.len() > 200
        || rules.iter().any(|rule| {
            rule.phrase.trim().is_empty()
                || rule.phrase.len() > 500
                || !(crate::review::supported_entity(&rule.entity_type)
                    || crate::review::custom_entity(&rule.entity_type))
        })
    {
        return Err(
            "Use up to 200 non-empty phrases of at most 500 bytes with valid categories".into(),
        );
    }
    Ok(())
}

#[tauri::command]
pub fn save_detection_rules(
    project_id: Option<String>,
    rules: Vec<DetectionRule>,
    vault: State<'_, VaultState>,
) -> Result<(), String> {
    vault.write(|opened| opened.repo.replace_rules(scope(&project_id), &rules))
}

#[tauri::command]
pub fn list_detection_rules(
    project_id: Option<String>,
    vault: State<'_, VaultState>,
) -> Result<Vec<DetectionRule>, String> {
    vault.read(|opened| opened.repo.rules(scope(&project_id)))
}

#[derive(Clone, Serialize, Deserialize)]
#[serde(default)]
pub struct DetectionOptions {
    pub language: String,
    pub session_rules: Vec<DetectionRule>,
    pub ignored_phrases: Vec<DetectionRule>,
    pub required_context: Vec<DetectionRule>,
}

impl Default for DetectionOptions {
    fn default() -> Self {
        Self {
            language: "en".into(),
            session_rules: vec![],
            ignored_phrases: vec![],
            required_context: vec![],
        }
    }
}

impl DetectionOptions {
    pub fn validate(&self) -> Result<(), String> {
        if !matches!(self.language.as_str(), "en" | "fr" | "es" | "ar") {
            return Err("Choose English, French, Spanish, or Arabic".into());
        }
        for rules in [
            &self.session_rules,
            &self.ignored_phrases,
            &self.required_context,
        ] {
            if rules.len() > 200
                || rules.iter().any(|rule| {
                    rule.phrase.trim().is_empty()
                        || rule.phrase.len() > 500
                        || !(crate::review::supported_entity(&rule.entity_type)
                    || crate::review::custom_entity(&rule.entity_type))
                })
            {
                return Err("Use up to 200 phrases per rule type, at most 500 UTF-8 bytes each, with valid categories".into());
            }
        }
        Ok(())
    }
}

#[tauri::command]
pub async fn detect_with_rules(
    app: tauri::AppHandle,
    state: State<'_, crate::engine::EngineState>,
    project_id: Option<String>,
    text: String,
    entities: Vec<String>,
    options: Option<DetectionOptions>,
    source_id: Option<String>,
    source_state: State<'_, crate::docx::DocxState>,
    vault: State<'_, VaultState>,
) -> Result<serde_json::Value, String> {
    let options = options.unwrap_or_default();
    options.validate()?;
    let (rules, epoch) = {
        let session = vault.enter()?;
        match &session.opened {
            Some(opened) => (opened.repo.rules(scope(&project_id))?, Some(session.epoch)),
            None => (Vec::new(), None),
        }
    };
    let structure = source_state.table_layout(source_id.as_deref(), &text)?;
    let result = crate::engine::detect_local(
        app, state.inner().clone(), text, entities, rules, options, structure,
    ).await;
    if let Some(epoch) = epoch {
        vault.enter()?.verify_epoch(epoch)?;
    }
    result
}

#[cfg(test)]
mod new_workflow_tests {
    #[test]
    fn detection_options_are_backward_compatible_and_bounded() {
        let defaults: super::DetectionOptions = serde_json::from_str("{}").unwrap();
        assert_eq!(defaults.language, "en");
        assert!(defaults.validate().is_ok());
        for language in ["en", "fr", "es", "ar"] {
            let options = super::DetectionOptions {
                language: language.into(),
                ..Default::default()
            };
            assert!(options.validate().is_ok());
        }
        let mut options = defaults;
        options.language = "unsupported".into();
        assert!(options.validate().is_err());
        options.language = "ar".into();
        options.ignored_phrases = vec![super::DetectionRule {
            phrase: "ع".repeat(251),
            entity_type: "PERSON".into(),
        }];
        assert!(options.validate().is_err());
        options.ignored_phrases = vec![
            super::DetectionRule {
                phrase: "Orange".into(),
                entity_type: "ORGANIZATION".into()
            };
            201
        ];
        assert!(options.validate().is_err());
    }

    #[test]
    fn resetting_requires_exact_explicit_confirmation() {
        assert!(super::check_reset_confirmation("").is_err());
        assert!(super::check_reset_confirmation("reset vault").is_err());
        assert!(super::check_reset_confirmation("RESET VAULT").is_ok());
    }

    #[test]
    fn all_new_categories_validate_and_receive_short_pseudonyms() {
        let categories = [
            "STREET_ADDRESS",
            "POSTAL_CODE",
            "DATE_TIME",
            "CREDIT_CARD",
            "IBAN_CODE",
            "IP_ADDRESS",
            "URL",
            "ID_NUMBER",
            "INDIRECT_IDENTIFIER",
        ];
        let mut data = super::SessionVault::default();
        for category in categories {
            let result = data
                .process(
                    "Example".into(),
                    vec![crate::review::ReviewedEntity {
                        id: "1".into(),
                        entity_type: category.into(),
                        text: "Example".into(),
                        start: 0,
                        end: 7,
                    }],
                    "pseudonymize",
                )
                .unwrap();
            assert!(result.text.ends_with("_001"));
            assert!(result.text.len() <= 12);
        }
    }

    #[test]
    #[ignore = "requires the local Python PDF export dependency"]
    fn native_export_bridge_returns_a_real_pdf() {
        let text = "Maya Chen\nmaya.chen@example.org";
        let review = [("PERSON", "Maya Chen"), ("EMAIL_ADDRESS", "maya.chen@example.org")]
            .map(|(category, value)| {
                let start = text.find(value).unwrap();
                crate::review::ReviewedEntity {
                    id: category.into(), entity_type: category.into(), text: value.into(),
                    start, end: start + value.len(),
                }
            });
        let record = super::SessionVault::default().process(text.into(), Vec::from(review), "pseudonymize").unwrap();
        let preview = super::make_review_preview(text, record).unwrap();
        let pdf = super::render_fresh_document(&preview.record.text, "pdf").unwrap();
        assert!(pdf.starts_with(b"%PDF"));
        assert!(pdf.len() > 500);
        let reopened = crate::documents::parse_snapshot("fictional.pdf", &pdf, 20 * 1024 * 1024).unwrap();
        assert!(reopened.text.contains("[PERSON_001]") && reopened.text.contains("[EMAIL_001]"));
        assert!(!reopened.text.contains("Maya Chen") && !reopened.text.contains("maya.chen@example.org"));
    }
}

#[cfg(test)]
mod large_text_processing_tests {
    #[test]
    fn larger_text_processes_and_restores_without_truncation() {
        let source = format!("{}John Smith", "ordinary text ".repeat(10_000));
        assert!(source.len() > 100_000);
        let end = source.chars().count();
        let mut vault = super::SessionVault::default();
        let result = vault
            .process(
                source.clone(),
                vec![crate::review::ReviewedEntity {
                    id: "large-tail".into(),
                    entity_type: "PERSON".into(),
                    text: "John Smith".into(),
                    start: end - 10,
                    end,
                }],
                "pseudonymize",
            )
            .unwrap();
        assert!(result.text.ends_with("PERSON_001"));
        assert_eq!(vault.restore(&result.id).unwrap(), source);
        assert!(
            vault
                .process("x".repeat(500_001), vec![], "anonymize")
                .is_err()
        );
        assert_eq!(vault.records.len(), 1);
    }
}

#[cfg(test)]
mod project_tests {
    use super::*;

    fn process(data: &mut SessionVault, project: &str) -> ProcessedRecord {
        data.update_project(Some(project), |scope| {
            scope.process(
                "Hiba Swaidan".into(),
                vec![ReviewedEntity {
                    id: "hit".into(),
                    entity_type: "PERSON".into(),
                    text: "Hiba Swaidan".into(),
                    start: 0,
                    end: 12,
                }],
                "pseudonymize",
            )
        })
        .unwrap()
    }

    #[test]
    fn projects_reuse_only_their_own_identities_and_keep_unique_tokens() {
        let mut data = SessionVault::default();
        let general = process(&mut data, "default");
        let first = data.create_project("Case A".into()).unwrap();
        let second = data.create_project("Case B".into()).unwrap();
        let a = process(&mut data, &first);
        let b = process(&mut data, &second);
        assert_eq!(a.text, process(&mut data, &first).text);
        assert_ne!(a.text, b.text);
        assert_ne!(general.text, a.text);
        assert_eq!(general.text, process(&mut data, "default").text);
        assert_eq!(data.project(Some(&first)).unwrap().pseudonyms.len(), 1);
        assert!(data.project(Some(&second)).unwrap().restore(&a.id).is_err());
        assert_eq!(
            data.project(Some(&first)).unwrap().restore(&a.id).unwrap(),
            "Hiba Swaidan"
        );
        let saved = serde_json::to_vec(&data).unwrap();
        let mut reopened: SessionVault = serde_json::from_slice(&saved).unwrap();
        assert_eq!(a.text, process(&mut reopened, &first).text);
        assert_eq!(b.text, process(&mut reopened, &second).text);
        assert!(reopened.project(Some("missing")).is_err());
    }

    #[test]
    fn projects_survive_encrypted_reopen_and_history_clear_is_scoped() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("projects.vault");
        let password = "project test passphrase";
        let mut vault = UnlockedVault::open(path.clone(), password, true).unwrap();
        let (a, b) = vault
            .update(|data| {
                Ok((
                    data.create_project("Case A".into())?,
                    data.create_project("Case B".into())?,
                ))
            })
            .unwrap();
        let first = vault.update(|data| Ok(process(data, &a))).unwrap();
        let second = vault.update(|data| Ok(process(data, &b))).unwrap();
        let encrypted = std::fs::read_to_string(&path).unwrap();
        assert!(!encrypted.contains("Hiba"));
        assert!(!encrypted.contains("Case A"));
        drop(vault);
        let mut reopened = UnlockedVault::open(path, password, false).unwrap();
        assert_eq!(
            first.text,
            reopened.update(|data| Ok(process(data, &a))).unwrap().text
        );
        reopened
            .update(|data| {
                data.update_project(Some(&a), |scope| {
                    scope.records.clear();
                    Ok(())
                })
            })
            .unwrap();
        assert!(reopened.data.project(Some(&a)).unwrap().records.is_empty());
        assert_eq!(reopened.data.project(Some(&a)).unwrap().pseudonyms.len(), 1);
        assert_eq!(
            reopened
                .data
                .project(Some(&b))
                .unwrap()
                .restore(&second.id)
                .unwrap(),
            "Hiba Swaidan"
        );
        assert_eq!(
            first.text,
            reopened.update(|data| Ok(process(data, &a))).unwrap().text
        );
    }

    #[test]
    fn deleting_mapping_is_project_scoped_persisted_and_never_reuses_tokens() {
        let directory = tempfile::tempdir().unwrap();
        let path = directory.path().join("deletion.vault");
        let password = "mapping deletion passphrase";
        let mut vault = UnlockedVault::open(path.clone(), password, true).unwrap();
        let a = vault
            .update(|data| data.create_project("Project A".into()))
            .unwrap();
        let b = vault
            .update(|data| data.create_project("Project B".into()))
            .unwrap();
        let first = vault.update(|data| Ok(process(data, &a))).unwrap();
        let other = vault.update(|data| Ok(process(data, &b))).unwrap();
        let identity = vault.data.project(Some(&a)).unwrap().pseudonyms[0]
            .id
            .clone();
        let before = serde_json::to_value(&vault.data).unwrap();
        assert!(
            vault
                .update(|data| data
                    .update_project(Some(&b), |project| project.delete_identity(&identity)))
                .is_err()
        );
        assert_eq!(before, serde_json::to_value(&vault.data).unwrap());
        vault
            .update(|data| {
                data.update_project(Some(&a), |project| project.delete_identity(&identity))
            })
            .unwrap();
        drop(vault);
        let mut reopened = UnlockedVault::open(path, password, false).unwrap();
        assert!(
            reopened
                .data
                .project(Some(&a))
                .unwrap()
                .pseudonyms
                .is_empty()
        );
        assert_eq!(
            reopened
                .data
                .project(Some(&a))
                .unwrap()
                .restore(&first.id)
                .unwrap(),
            "Hiba Swaidan"
        );
        assert_eq!(
            other.text,
            reopened.update(|data| Ok(process(data, &b))).unwrap().text
        );
        let fresh = reopened.update(|data| Ok(process(data, &a))).unwrap();
        assert_ne!(fresh.text, first.text);
        assert_ne!(fresh.text, other.text);
        assert!(
            reopened
                .update(|data| data
                    .update_project(Some(&a), |project| project.delete_identity(&identity)))
                .is_err()
        );
        let general = reopened
            .update(|data| data.save_identity("PERSON", "John Smith", ""))
            .unwrap();
        reopened
            .update(|data| {
                data.update_project(None, |project| project.delete_identity(&general.id))
            })
            .unwrap();
        let new_general = reopened
            .update(|data| data.save_identity("PERSON", "John Smith", ""))
            .unwrap();
        assert_ne!(general.pseudonym, new_general.pseudonym);
    }

    #[test]
    fn normalized_lookup_keeps_abbreviations_and_categories_separate_after_reopen() {
        let mut data = SessionVault::default();
        let a = data.create_project("A".into()).unwrap();
        let b = data.create_project("B".into()).unwrap();
        let mut save = |project: &str, category: &str, value: &str| {
            data.update_project(Some(project), |scope| {
                scope.save_identity(category, value, "")
            })
            .unwrap()
        };
        let original = save(&a, "PERSON", "Hiba Swaidan");
        for name in ["hiba swaidan", "HIBA SWAIDAN", " Hiba   Swaidan "] {
            assert_eq!(save(&a, "PERSON", name).id, original.id);
        }
        for name in ["Hiba", "H. Swaidan"] {
            assert_ne!(save(&a, "PERSON", name).id, original.id);
        }
        assert_ne!(save(&a, "ORGANIZATION", "Hiba Swaidan").id, original.id);
        assert_ne!(
            save(&b, "PERSON", "Hiba Swaidan").pseudonym,
            original.pseudonym
        );
        let encoded = serde_json::to_string(&data).unwrap();
        assert!(!encoded.contains("identity_index"));
        assert!(!encoded.contains("project_index"));
        let mut reopened: SessionVault = serde_json::from_str(&encoded).unwrap();
        assert_eq!(
            reopened
                .update_project(Some(&a), |scope| scope.save_identity(
                    "PERSON",
                    "HIBA SWAIDAN",
                    ""
                ))
                .unwrap()
                .id,
            original.id
        );
        // Removing a middle entry must not leave cached vector positions stale.
        reopened
            .update_project(Some(&a), |scope| scope.delete_identity(&original.id))
            .unwrap();
        let short = reopened
            .update_project(Some(&a), |scope| scope.save_identity("PERSON", "Hiba", ""))
            .unwrap();
        assert_eq!(short.original, "Hiba");
        assert_eq!(reopened.project(Some(&a)).unwrap().pseudonyms.len(), 3);
    }

    #[test]
    fn project_deletion_requires_confirmation_persists_and_reserves_tokens() {
        let dir = tempfile::tempdir().unwrap();
        let path = dir.path().join("project-delete.vault");
        let password = "project deletion test password";
        let mut vault = UnlockedVault::open(path.clone(), password, true).unwrap();
        let a = vault
            .update(|data| data.create_project("Case A".into()))
            .unwrap();
        let b = vault
            .update(|data| data.create_project("Case B".into()))
            .unwrap();
        let first = vault.update(|data| Ok(process(data, &a))).unwrap();
        let other = vault.update(|data| Ok(process(data, &b))).unwrap();
        let before = serde_json::to_value(&vault.data).unwrap();
        assert!(
            vault
                .update(|data| data.delete_project(&a, "wrong"))
                .is_err()
        );
        assert!(
            vault
                .update(|data| data.delete_project("default", "General"))
                .is_err()
        );
        assert_eq!(before, serde_json::to_value(&vault.data).unwrap());
        vault
            .update(|data| data.delete_project(&a, "Case A"))
            .unwrap();
        drop(vault);
        let mut reopened = UnlockedVault::open(path, password, false).unwrap();
        assert!(reopened.data.project(Some(&a)).is_err());
        assert_eq!(
            reopened
                .data
                .project(Some(&b))
                .unwrap()
                .restore(&other.id)
                .unwrap(),
            "Hiba Swaidan"
        );
        let c = reopened
            .update(|data| data.create_project("Case A".into()))
            .unwrap();
        assert_ne!(c, a);
        let fresh = reopened.update(|data| Ok(process(data, &c))).unwrap();
        assert_ne!(fresh.text, first.text);
        assert_ne!(fresh.text, other.text);
        assert!(
            reopened
                .update(|data| data.delete_project(&a, "Case A"))
                .is_err()
        );
    }

    #[test]
    fn legacy_vaults_keep_mappings_in_general_and_names_are_validated() {
        let mut legacy = SessionVault::default();
        let old = process(&mut legacy, "default");
        let mut json = serde_json::to_value(&legacy).unwrap();
        json.as_object_mut().unwrap().remove("projects");
        let mut upgraded: SessionVault = serde_json::from_value(json).unwrap();
        assert_eq!(old.text, process(&mut upgraded, "default").text);
        assert!(upgraded.create_project(" ".into()).is_err());
        assert!(upgraded.create_project("General".into()).is_err());
        upgraded.create_project("Case".into()).unwrap();
        assert!(upgraded.create_project(" case ".into()).is_err());
        let before = serde_json::to_value(&upgraded).unwrap();
        let output = upgraded
            .project(Some("default"))
            .unwrap()
            .clone()
            .process(
                "Hiba".into(),
                vec![ReviewedEntity {
                    id: "1".into(),
                    entity_type: "PERSON".into(),
                    text: "Hiba".into(),
                    start: 0,
                    end: 4,
                }],
                "anonymize",
            )
            .unwrap();
        assert_eq!(output.text, "PERSON_001");
        assert_eq!(before, serde_json::to_value(&upgraded).unwrap());
    }
}

#[cfg(test)]
mod vault_session_tests {
    use super::VaultSession;

    #[test]
    fn an_action_cannot_continue_after_an_epoch_transition() {
        let mut session = VaultSession::default();
        let in_flight = session.epoch;
        assert!(session.verify_epoch(in_flight).is_ok());
        session.advance().unwrap();
        assert!(session.verify_epoch(in_flight).is_err());
    }
}
