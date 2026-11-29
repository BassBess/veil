"""Exposed fictional regression documents. Inline labels define exact source offsets."""
from hashlib import sha256
import re

MARKED = re.compile(r"\[([A-Z_]+)\|([^\]]+)\]")
POLICY = ("Protect selected named types, identifiers, specific dates and explicitly annotated "
          "indirect descriptions. Calendar month and relative date controls are annotated "
          "only where marked. General monetary amounts and public citations are outside this fixture policy. "
          "Ambiguous referents have no fine category and are excluded from the protection gold.")

CASES = [
    ("en", "legal", "Following the acquisition of [ORGANIZATION|Ashford Technologies], [PERSON|Daniel Mercer] assumed responsibility for operations in [CITY|Manchester]. The legal department reviewed cases no.[ID_NUMBER|12345/08] and [ID_NUMBER|23456/09]. Further correspondence should be directed to [EMAIL_ADDRESS|daniel(at)example(dot)com]."),
    ("en", "business", "The restructuring was approved during Tuesday's meeting. [PERSON|Eleanor Whitmore] will oversee the transition alongside [PERSON|Marcus Bell]. [FAMILY_NAME|Whitmore] is expected to travel from [CITY|Bristol] to [CITY|Rotterdam] before joining the regional team at [ORGANIZATION|Northbridge Consulting]. [ORGANIZATION|Northbridge] has already contacted its former director regarding the outstanding agreement. The remaining documents were forwarded to [EMAIL_ADDRESS|e.whitmore@northbridge.example]."),
    ("en", "ambiguity", "[PERSON|Jordan] reviewed the quarterly figures before departing for [COUNTRY|Jordan]. [ORGANIZATION|Apple] supplied the equipment, while an apple and some coffee were left on the conference table. [PERSON|Rose] contacted her colleague, [PERSON|Oliver Stone], regarding the damaged stone flooring. The discussion continued throughout [DATE_TIME|May], although the contractor may request an extension. The system consumed 768 MiB of memory during the initial assessment."),
    ("ar", "business", "عقب الاجتماع الذي عُقد في [CITY|بيروت]، تولّت [PERSON|ليلى منصور] الإشراف على المشروع بالتعاون مع [ORGANIZATION|مؤسسة الأفق للتنمية الاجتماعية]. وأوضح [PERSON|كريم الحداد] أن الفريق سينتقل إلى [CITY|طرابلس] خلال الأسبوع المقبل. وأكدت [FAMILY_NAME|منصور] أن المؤسسة ستواصل التنسيق مع [ORGANIZATION|جامعة القديس يوسف]، رغم انسحاب [ORGANIZATION|شركة الشرق للاستشارات] من الاتفاقية."),
    ("fr", "legal", "À la suite de la réunion tenue à [CITY|Strasbourg], [PERSON|Camille Laurent] a transmis le dossier à [PERSON|Antoine Moreau], avocat auprès du cabinet [ORGANIZATION|Delmas & Associés]. [FAMILY_NAME|Laurent] a précisé que le litige concernait les contrats conclus avec la société [ORGANIZATION|Novalis Énergie]. [AMBIGUOUS|Delmas] a demandé le versement de 18 750 euros avant le [DATE_TIME|15 décembre]. Les pièces originales sont conservées au [STREET_ADDRESS|27 rue des Lilas], [POSTAL_CODE|67000] [CITY|Strasbourg]."),
    ("es", "business", "Tras la salida de [PERSON|Inés Valcárcel], la dirección de [ORGANIZATION|Grupo Altamira] encargó a [PERSON|Rodrigo Salvatierra] la supervisión de las oficinas de [CITY|Sevilla] y [CITY|Málaga]. [FAMILY_NAME|Salvatierra] viajará a [CITY|Córdoba] para reunirse con los representantes de [ORGANIZATION|Fundación Horizonte]. La documentación relacionada con los expedientes n.º [ID_NUMBER|48321/24] y [ID_NUMBER|59102/25] permanece archivada en la sede central. El presupuesto aprobado asciende a 42.500 euros."),
    ("en", "clinical", "🧪 Dr. [PERSON|Sárah O’Neill] reviewed the notes. The referral was sent to [ORGANIZATION|Harbor Health Network] ([ORGANIZATION|HHN]). [ORGANIZATION|HHN] asked for follow-up from [INDIRECT_IDENTIFIER|the only pediatric surgeon on the island]."),
    ("en", "administrative", "[PERSON|Alex Martin] filed one report. A different [PERSON|Alex Martin] filed another. Section 00123/08 and version 3.4.2 appear in the public index."),
    ("en", "negative", "The apple was sliced, the schedule may change, and the stone was quiet. The installer reserved 768 MiB and described Section 12345/08 in the manual."),
    ("en", "negative", "Cedar smelled pleasant after rain. Notes arrived after lunch. The e-mail tutorial shows an (at) token and later describes a (dot) operator."),
    ("fr", "academic", "[PERSON|Nora Le Guen] et [PERSON|Idriss Ben Salah] ont signé le protocole pour [ORGANIZATION|Institut des Sciences du Littoral]. [FAMILY_NAME|Le Guen] a ensuite pris le train pour [CITY|Niort]."),
    ("fr", "negative", "La note cite la section 12345/08. La salle était vide et la porte est restée fermée."),
    ("fr", "administrative", "🧪 [PERSON|Éva Monteil] a reçu un courrier de [ORGANIZATION|Ateliers d’Armor] à [CITY|Quimper]. Contact à [EMAIL_ADDRESS|courrier@example.org]."),
    ("es", "clinical", "La doctora [PERSON|Nuria López-Ferré] examinó el informe. [PERSON|Ramón López-Ferré] participó después. [FAMILY_NAME|López-Ferré] firmó otra nota sin inicial."),
    ("es", "academic", "[ORGANIZATION|Instituto de Estudios Marinos] ([ORGANIZATION|IEM]) publicó su informe junto con [ORGANIZATION|Instituto Europeo Monetario] ([ORGANIZATION|IEM]). Participó [PERSON|Óscar de la Vega]."),
    ("es", "negative", "La sección 12345/08 sigue publicada. El proceso se detuvo por falta de 768 MiB de memoria."),
    ("ar", "vocalized", "🧪 ذَهَبَ [PERSON|عَبْدُ اللَّهِ النَّجَّار] إلى [CITY|بَيْرُوت]، والتقى [PERSON|أبو زيد الحسن] فِي [ORGANIZATION|جامعة الميناء]."),
    ("ar", "mixed", "قال [PERSON|سامر الحداد] إن العمل ب[CITY|بيروت] سيبدأ قريبًا، ثم قالت [PERSON|هالة الحداد] ذلك أيضًا. رقم القضية [ID_NUMBER|٠٠٣٤٥\u200f/٠٩]؛ الصفحة ١٢٣٤٥/٠٨ منشورة."),
    ("ar", "negative", "أوضح المشرف أن المؤسسة ستنشر النظام في الإصدار ٣.٨.٢. وبلغت الذاكرة ٧٦٨ ميبيبايت."),
]
LONG = {
    "en": ("The documents were filed after analysis. ", "[PERSON|Maya Vander Meer] signed. ", "[FAMILY_NAME|Meer] requested a copy from [CITY|Ghent]."),
    "fr": ("Les documents publics sont classés après la séance. ", "[PERSON|Sana Bérard] a signé. ", "[FAMILY_NAME|Bérard] a répondu depuis [CITY|Tours]."),
    "es": ("El informe público quedó archivado después de la reunión. ", "[PERSON|Nadia Villamar] firmó. ", "[FAMILY_NAME|Villamar] respondió desde [CITY|León]."),
    "ar": ("تمت مراجعة الوثائق المنشورة خلال الجلسة. ", "وقع [PERSON|نادر الصالح]. ", "ورد [FAMILY_NAME|الصالح] من [CITY|صيدا]."),
}


def fixture_rows():
    long_cases = [(lang, "long", filler * 24 + first + filler * 160 + last)
                  for lang, (filler, first, last) in LONG.items()]
    for index, (lang, domain, marked) in enumerate([*CASES, *long_cases]):
        parts, labels, ambiguous, cursor, offset = [], [], [], 0, 0
        for hit in MARKED.finditer(marked):
            prefix, value = marked[cursor:hit.start()], hit[2]
            start = offset + len(prefix)
            offset = start + len(value)
            parts.extend((prefix, value))
            if hit[1] == "AMBIGUOUS":
                ambiguous.append((start, offset))
            else:
                labels.append({"type": hit[1], "start": start, "end": offset,
                               "identifier": "INDIRECT" if hit[1] == "INDIRECT_IDENTIFIER" else
                               "DIRECT" if hit[1] in {"ID_NUMBER", "EMAIL_ADDRESS"} else "QUASI"})
            cursor = hit.end()
        parts.append(marked[cursor:])
        ident = sha256(f"veil-phase5-fixtures-v1|{index}".encode()).hexdigest()[:24]
        yield {"id": ident, "cluster": f"phase5-authored-{domain}", "suite": "phase5-manual",
               "role": "authored", "lang": lang, "text": "".join(parts), "gold": labels, "ambiguous": ambiguous}
