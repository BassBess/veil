type VaultIdentity = { original: string; entity_type: string };
type VaultMatch = { start: number; end: number; text: string; entity_type: string };

const MAX_MATCHES = 20_000;
const word = (character: string | undefined) => !!character && /[\p{L}\p{N}\p{M}_]/u.test(character);
const escapeLiteral = (value: string) => value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

export function findVaultMatches(source: string, identities: VaultIdentity[], categories: string[]) {
  const enabled = new Set(categories);
  const values = new Map<string, Set<string>>();
  for (const identity of identities) {
    const value = identity.original.trim();
    if (!value || !enabled.has(identity.entity_type)) continue;
    const types = values.get(value) ?? new Set<string>();
    types.add(identity.entity_type);
    values.set(value, types);
  }

  const chars = Array.from(source);
  const offsets = new Map<number, number>();
  let units = 0;
  for (const [index, character] of chars.entries()) {
    offsets.set(units, index);
    units += character.length;
  }
  offsets.set(units, chars.length);

  const candidates: Array<VaultMatch & { ambiguous: boolean }> = [];
  for (const [value, types] of values) {
    for (const hit of source.matchAll(new RegExp(escapeLiteral(value), "gu"))) {
      const start = offsets.get(hit.index);
      const end = offsets.get(hit.index + value.length);
      if (start === undefined || end === undefined) continue;
      if (word(chars[start - 1]) || word(chars[end])) continue;
      if (candidates.length >= MAX_MATCHES) {
        throw new Error("Too many Vault matches. Split the document and try again.");
      }
      candidates.push({ start, end, text: hit[0], entity_type: [...types][0], ambiguous: types.size > 1 });
    }
  }

  candidates.sort((left, right) => left.start - right.start || right.end - left.end);
  const matches: VaultMatch[] = [];
  let ambiguous = 0;
  let end = 0;
  for (const candidate of candidates) {
    if (candidate.start < end) continue;
    end = candidate.end;
    if (candidate.ambiguous) {
      ambiguous++;
      continue;
    }
    matches.push({ start: candidate.start, end, text: candidate.text, entity_type: candidate.entity_type });
  }
  return { matches, ambiguous };
}
