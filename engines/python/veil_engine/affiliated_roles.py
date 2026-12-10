"""Conservative suggestions for an explicitly unique, affiliated specialist role."""
import re

# Each expression needs a person role, an affiliation and a specialty.
# The cue describes asserted uniqueness inside the document.
PATTERNS = {
    "en": r"the (?:only|sole) (?:lecturer|teacher|professor|researcher|technician|archivist|engineer|nurse)"
          r" (?:in|at|of) (?:his|her|their) (?:department|institute|faculty|laboratory|cent(?:re|er))"
          r" speciali[sz](?:ing|ed) in ",
    "fr": r"(?:la seule|le seul) (?:enseignant[e]?|professeur[e]?|chercheu(?:r|se)|technicien(?:ne)?|archiviste|ingénieur[e]?)"
          r" (?:de son|de sa|dans son|dans sa) (?:département|institut|faculté|laboratoire|centre)"
          r" spécialisé[e]? en ",
    "es": r"(?:la única|el único) (?:profesor[a]?|investigador[a]?|técnic[oa]|archivista|ingenier[oa])"
          r" de su (?:departamento|instituto|facultad|laboratorio|centro) especializad[oa] en ",
    "ar": r"(?:المدر[ّ]?س|المدر[ّ]?سة|الباحث|الباحثة|المهندس|المهندسة|الفني|الفنية)"
          r" الوحيد(?:ة)? في (?:قسم|معهد|مختبر|مركز)(?:ه|ها) المتخصص(?:ة)? في ",
}
SPECIALTY = r"[^\W\d_][^\d\n,.;:!?،؛؟|]{2,70}?(?=[ \t]*[,.;!?،؛؟\n]|$)"
ROLE_SPANS = {
    language: re.compile(r"(?<!\w)(?:" + pattern + ")" + SPECIALTY, re.IGNORECASE)
    for language, pattern in PATTERNS.items()
}


class AffiliatedRoles:
    def detect(self, request):
        if "INDIRECT_IDENTIFIER" not in request.entities:
            return []
        pattern = ROLE_SPANS.get(request.language)
        if pattern is None:
            return []
        results = []
        for index, match in enumerate(pattern.finditer(request.text)):
            if index % 64 == 0:
                request.checkpoint()
            start = match.start()
            value = match.group().rstrip()
            results.append({
                "start": start, "end": start + len(value), "text": value,
                "entity_type": "INDIRECT_IDENTIFIER", "source": "explicit affiliated role",
                "confidence": .6, "requires_review": True,
            })
        return results
