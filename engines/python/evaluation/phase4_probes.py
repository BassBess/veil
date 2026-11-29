"""Authored regression probes with explicit sensitivity and original offsets."""
from hashlib import sha256

POSITIVE = {
    "en": [
        ("Morgan Whitaker approved the restructuring. Cedar Technology Services submitted its annual report. "
         "Cedar Technology Services then sent a copy to Nadia Owens in Portland.",
         {"PERSON": ["Morgan Whitaker", "Nadia Owens"], "ORGANIZATION": ["Cedar Technology Services"],
          "LOCATION": ["Portland"]}),
        ("The claimant forwarded the invoices from Cedar Bay. The clerk recorded Case no.00123/08, "
         "12345/09 and 12346/10. Section 00123/08 stayed on the public index.",
         {"LOCATION": ["Cedar Bay"], "ID_NUMBER": ["00123/08", "12345/09", "12346/10"]}),
    ],
    "fr": [
        ("Maëlle D’Arcy a pris connaissance du rapport. Le cabinet Rivage Conseil a ensuite transmis les "
         "pièces à Nadia Aubry, qui attendait la décision à Lyon.",
         {"PERSON": ["Maëlle D’Arcy", "Nadia Aubry"], "ORGANIZATION": ["Rivage Conseil"], "LOCATION": ["Lyon"]}),
        ("Le greffier a joint la requête nº 00123/08 et 23456/09 au dossier. La section 00123/08 demeure publique.",
         {"ID_NUMBER": ["00123/08", "23456/09"]}),
    ],
    "es": [
        ("María Valdés leyó el borrador antes de enviarlo. Cooperativa Costa Azul respondió desde "
         "Córdoba y Camila Herrera archivó la contestación.",
         {"PERSON": ["María Valdés", "Camila Herrera"], "ORGANIZATION": ["Cooperativa Costa Azul"],
          "LOCATION": ["Córdoba"]}),
        ("El tribunal acumuló el expediente n.º00123/08 y 23456/09. Sección 00123/08 es una cita pública.",
         {"ID_NUMBER": ["00123/08", "23456/09"]}),
    ],
    "ar": [
        ("أرسلت ليلى منصور تقرير المراجعة إلى شركة شروق الأفق. وقّع سامر ناصر على النسخة النهائية في بيروت.",
         {"PERSON": ["ليلى منصور", "سامر ناصر"], "ORGANIZATION": ["شركة شروق الأفق"], "LOCATION": ["بيروت"]}),
        ("🧪 تضمّن القرار أرقام القضايا ٠٠١٢٣\u200f/٠٨، و٢٣٤٥٦/٠٩. الصفحة ٠٠١٢٣\u200f/٠٨ مرجع عام.",
         {"ID_NUMBER": ["٠٠١٢٣\u200f/٠٨", "٢٣٤٥٦/٠٩"]}),
    ],
}
NEGATIVE = {
    "en": ["The floor was dry after the rain.", "The box held a cedar board and a red apple.",
           "Set the allocation to 768 MiB before loading the file.", "Version 3.8.2 fixes the parser.",
           "Section 12345/08 and Table 5 are public citations.", "Set the ratio to 12345/08 + 2."],
    "fr": ["La porte reste fermée jusqu'à la fin de la séance.", "Le panier contient des pommes et du pain.",
           "La mémoire allouée est de 768 MiB.", "La version 3.8.2 corrige le calcul.",
           "La section 12345/08 figure dans le règlement public.", "Le rapport entre les poids vaut 125 ÷ 4."],
    "es": ["La sesión terminó sin modificaciones.", "Quedó una manzana roja en la mesa.",
           "El búfer ocupa 768 MiB.", "La versión 3.8.2 corrige el lector.",
           "La sección 12345/08 es una cita pública.", "La proporción indicada es 125 ÷ 4."],
    "ar": ["انتهى الاجتماع بعد مراجعة بنود الخطة.", "بقيت تفاحة حمراء على الطاولة.",
           "يستخدم البرنامج ٧٦٨ ميبيبايت من الذاكرة.", "يصلح الإصدار ٣.٨.٢ خطأ القراءة.",
           "القسم ١٢٣٤٥/٠٨ مقتبس من النص المنشور.", "الناتج الحسابي هو ١٢٥ ÷ ٤."],
}


def fixture_rows():
    for language, positive in POSITIVE.items():
        paragraph = (NEGATIVE[language][0] + " ") * 180
        cases = [
            *positive,
            (paragraph + positive[0][0], positive[0][1]),
            *((text, {}) for text in NEGATIVE[language]),
        ]
        for index, (text, labels) in enumerate(cases):
            gold = []
            for label, phrases in labels.items():
                for phrase in phrases:
                    first = text.index(phrase)
                    starts = [first]
                    if label == "ORGANIZATION":
                        repeat = text.find(phrase, first + len(phrase))
                        if repeat >= 0:
                            starts.append(repeat)
                    gold.extend({"type": label, "start": start, "end": start + len(phrase)} for start in starts)
            identity = sha256(f"veil-phase4-authored-v1|{language}|{index}".encode()).hexdigest()[:24]
            yield {"id": identity, "cluster": f"authored-{language}", "suite": "authored",
                   "role": "authored", "lang": language, "text": text, "gold": gold}
