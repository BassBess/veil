"""Review suggestions from cells recorded during canonical spreadsheet extraction."""
import re
import unicodedata

COMPONENT = "spreadsheet-staff-ids-v1"
CATEGORY = "EMPLOYEE_ID"
HEADERS = {
    "en": {"employee id", "staff id"},
    "fr": {"matricule employé", "matricule salarié"},
    "es": {"id de empleado", "número de empleado"},
    "ar": {"رقم الموظف", "معرف الموظف"},
}
CODE = re.compile(r"[A-Z]{2}-[0-9]{5}", re.ASCII)


def normalized_header(value, language):
    value = unicodedata.normalize("NFC", value)
    if language == "ar":
        value = "".join(c for c in value if unicodedata.category(c) != "Mn" and c != "ـ")
    return " ".join(value.casefold().split())


class SpreadsheetStaffIds:
    def detect(self, request):
        from veil_engine.document_parser import MAX_STRUCTURED_CELLS

        layout = request.structure
        if not isinstance(layout, dict) or layout.get("complete") is not True:
            return []
        cells = layout.get("cells")
        if not isinstance(cells, list) or len(cells) > MAX_STRUCTURED_CELLS:
            return []
        headers = set()
        found = []
        previous = (-1, -1, -1)
        previous_end = 0
        for index, cell in enumerate(cells):
            if index % 256 == 0:
                request.checkpoint()
            if not isinstance(cell, dict):
                return []
            table, row, column, start, end = (cell.get(k) for k in ("table", "row", "column", "start", "end"))
            if any(type(v) is not int or v < 0 for v in (table, row, column, start, end)):
                return []
            position = table, row, column
            if position <= previous or not previous_end <= start < end <= len(request.text):
                return []
            previous, previous_end = position, end
            value = request.text[start:end]
            key = table, column
            if row == 0:
                if normalized_header(value, request.language) in HEADERS[request.language]:
                    headers.add(key)
            elif key in headers and CODE.fullmatch(value):
                found.append({"start": start, "end": end, "text": value, "entity_type": CATEGORY,
                              "confidence": .75, "source": COMPONENT, "provenance": [COMPONENT],
                              "requires_review": True})
        return found
