#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "${1:-$HOME/Downloads/veil-phase7}"
export VEIL73_ROOT="$PWD" VEIL73_WORK="$PWD/research/phase7"
export VEIL_DEV_PYTHON="$VEIL73_WORK/.venv/native/bin/python"
export VEIL_PHASE7_TEST_CATALOG="$VEIL73_WORK/assets/v1-catalog"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 ORT_DISABLE_TELEMETRY=1
export OPENBLAS_NUM_THREADS=2 OMP_NUM_THREADS=2 PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1
test -x "$VEIL_DEV_PYTHON" || { echo "Missing $VEIL_DEV_PYTHON" >&2; exit 1; }
nix develop --offline -c env PYTHONPATH="$VEIL73_WORK/.venv/extra:$PWD/engines/python:$VEIL73_WORK/experiments" "$VEIL_DEV_PYTHON" -u - <<'PY'
"""D5. Retrospective independent sentence scoring diagnostics. No deployment settings."""
import json,os,tempfile,hashlib
from pathlib import Path
from collections import Counter
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.preprocessing import normalize
from veil_engine.local_only import offline
offline()
from prepare import ROOT,encode
from evaluation.semantic_models import Encoder
languages=('en','ar','fr','es')
dataset="""ferry
We spoke to [the only mechanic licensed to repair both island ferries] after lunch.|We spoke to a mechanic about the only ferry still running after lunch.
تحدثنا بعد الغداء مع [الميكانيكي الوحيد المرخص له بإصلاح عبارتي الجزيرة].|تحدثنا مع ميكانيكي عن العبارة الوحيدة التي تعمل بعد الغداء.
Après le déjeuner, nous avons parlé [au seul mécanicien habilité à réparer les deux ferries de l’île].|Nous avons parlé à un mécanicien du seul ferry encore en service après le déjeuner.
Después de comer hablamos con [el único mecánico autorizado para reparar los dos ferris de la isla].|Hablamos con un mecánico sobre el único ferri que sigue en servicio después de comer.

school
[The first graduate of our village school to earn a doctorate] sent a letter.|A graduate sent a letter about the first year of our village school.
أرسل [أول خريج من مدرسة قريتنا يحصل على الدكتوراه] رسالة.|أرسل أحد الخريجين رسالة عن السنة الأولى لمدرسة قريتنا.
[La première diplômée de notre école de village à obtenir un doctorat] a envoyé une lettre.|Une diplômée a envoyé une lettre sur la première année de notre école de village.
[La primera graduada de la escuela del pueblo en obtener un doctorado] envió una carta.|Una graduada envió una carta sobre el primer año de la escuela del pueblo.

radio
The guest was [the host of the local midnight jazz show who also runs the town bakery].|The guest discussed the local midnight jazz show and the opening hours of bakeries.
كان الضيف [مقدم برنامج الجاز المحلي في منتصف الليل الذي يدير أيضا مخبز البلدة].|تحدث الضيف عن برنامج الجاز المحلي في منتصف الليل ومواعيد عمل المخابز.
Notre invité était [l’animateur de l’émission locale de jazz de minuit qui tient aussi la boulangerie du village].|Notre invité a parlé de l’émission locale de jazz de minuit et des horaires des boulangeries.
El invitado era [el presentador del programa local de jazz de medianoche que también dirige la panadería del pueblo].|El invitado habló del programa local de jazz de medianoche y del horario de las panaderías.

museum
Before the vote, [the curator who recovered the museum’s stolen ivory compass] resigned.|Before the vote, a curator discussed how museums recover stolen objects.
استقال قبل التصويت [أمين المتحف الذي استعاد البوصلة العاجية المسروقة من المتحف].|تحدث أحد أمناء المتاحف قبل التصويت عن كيفية استعادة القطع المسروقة.
Avant le vote, [la conservatrice qui a retrouvé la boussole en ivoire volée au musée] a démissionné.|Avant le vote, une conservatrice a expliqué comment les musées retrouvent les objets volés.
Antes de la votación dimitió [la conservadora que recuperó la brújula de marfil robada del museo].|Antes de la votación una conservadora explicó cómo recuperan los museos los objetos robados.

triplets
Please call [the father of the triplets born during the clinic’s opening ceremony] tomorrow.|Please call a parent tomorrow to discuss the clinic’s opening ceremony.
يرجى الاتصال غدا [بوالد التوائم الثلاثة الذين ولدوا أثناء حفل افتتاح العيادة].|يرجى الاتصال غدا بأحد أولياء الأمور لمناقشة حفل افتتاح العيادة.
Merci de rappeler [le père des triplés nés pendant l’inauguration de la clinique] demain.|Merci de rappeler un parent demain pour discuter de l’inauguration de la clinique.
Llama mañana [al padre de los trillizos nacidos durante la inauguración de la clínica].|Llama mañana a un padre para hablar sobre la inauguración de la clínica.

stadium
[The architect of the city’s new floating stadium] declined to comment.|An architect declined to comment on the cost of floating stadiums.
رفض [مصمم الملعب العائم الجديد في المدينة] التعليق.|رفض مهندس معماري التعليق على تكلفة الملاعب العائمة.
[L’architecte du nouveau stade flottant de la ville] a refusé de commenter.|Un architecte a refusé de commenter le coût des stades flottants.
[El arquitecto del nuevo estadio flotante de la ciudad] se negó a comentar.|Un arquitecto se negó a comentar el coste de los estadios flotantes.

orchard
The appeal came from [the last grower of blue pears in the valley].|The appeal came from a grower after the last pear harvest in the valley.
قدم الاستئناف [آخر مزارع يزرع الإجاص الأزرق في الوادي].|قدم مزارع الاستئناف بعد آخر موسم لقطاف الإجاص في الوادي.
Le recours vient [du dernier producteur de poires bleues de la vallée].|Un producteur a déposé un recours après la dernière récolte de poires dans la vallée.
El recurso lo presentó [el último productor de peras azules del valle].|Un productor presentó el recurso tras la última cosecha de peras del valle.

choir
At rehearsal I met [the choir director married to the current mayor of our town].|At rehearsal I met a choir director who had attended a public talk by a mayor.
قابلت في التدريب [قائدة الجوقة المتزوجة من رئيس بلديتنا الحالي].|قابلت في التدريب قائدة جوقة حضرت محاضرة عامة لرئيس بلدية.
À la répétition, j’ai rencontré [la cheffe de chœur mariée au maire actuel de notre commune].|À la répétition, j’ai rencontré une cheffe de chœur qui avait assisté à une conférence publique d’un maire.
En el ensayo conocí a [la directora del coro casada con el actual alcalde del pueblo].|En el ensayo conocí a una directora de coro que había asistido a una charla pública de un alcalde.

snow
[The driver who delivered the town’s emergency supplies by dogsled during the blizzard] is back.|A driver is back after a training course on delivering supplies during blizzards.
عاد [السائق الذي نقل إمدادات الطوارئ للبلدة بزلاجة تجرها الكلاب أثناء العاصفة الثلجية].|عاد سائق بعد دورة تدريبية عن نقل الإمدادات أثناء العواصف الثلجية.
[Le chauffeur qui a livré les secours au village en traîneau à chiens pendant le blizzard] est revenu.|Un chauffeur est revenu d’une formation sur la livraison de secours pendant les tempêtes de neige.
[El conductor que llevó suministros de emergencia al pueblo en trineo de perros durante la nevada] ha vuelto.|Un conductor ha vuelto de un curso sobre la entrega de suministros durante las nevadas.

chess
They thanked [the youngest player ever to win our regional chess championship] in public.|They thanked a player in public for explaining the rules to the youngest chess players.
شكروا علنا [أصغر لاعب فاز ببطولة منطقتنا للشطرنج على الإطلاق].|شكروا لاعبا علنا لأنه شرح القواعد لأصغر لاعبي الشطرنج.
Ils ont remercié publiquement [le plus jeune vainqueur de l’histoire de notre championnat régional d’échecs].|Ils ont remercié publiquement un joueur qui a expliqué les règles aux plus jeunes joueurs d’échecs.
Agradecieron en público a [la jugadora más joven en ganar nuestro campeonato regional de ajedrez].|Agradecieron en público a una jugadora que explicó las reglas a los ajedrecistas más jóvenes.

lighthouse
Our guide used to be [the sole keeper of the lighthouse on the northern cape].|Our guide used to work at sea and described the sole lighthouse on the northern cape.
كان مرشدنا [الحارس الوحيد لمنارة الرأس الشمالي].|كان مرشدنا يعمل في البحر ووصف المنارة الوحيدة على الرأس الشمالي.
Notre guide était autrefois [le seul gardien du phare du cap nord].|Notre guide travaillait en mer et a décrit le seul phare du cap nord.
Nuestro guía fue [el único farero del cabo norte].|Nuestro guía trabajaba en el mar y describió el único faro del cabo norte.

library
During the break [the librarian who founded the county’s first mobile library] took questions.|During the break a librarian took questions about the first book on the mobile library shelf.
أجابت خلال الاستراحة [أمينة المكتبة التي أسست أول مكتبة متنقلة في المقاطعة] عن الأسئلة.|أجابت أمينة مكتبة خلال الاستراحة عن أسئلة حول أول كتاب على رف المكتبة المتنقلة.
Pendant la pause, [la bibliothécaire qui a fondé le premier bibliobus du département] a répondu aux questions.|Pendant la pause, une bibliothécaire a répondu aux questions sur le premier livre du bibliobus.
Durante el descanso [la bibliotecaria que fundó la primera biblioteca móvil del condado] respondió a preguntas.|Durante el descanso una bibliotecaria respondió a preguntas sobre el primer libro de la biblioteca móvil.

rescue
An interview with [the diver who rescued both passengers from the sunken tram] aired yesterday.|An interview with a diver about how to rescue passengers from submerged vehicles aired yesterday.
أذيعت أمس مقابلة مع [الغواص الذي أنقذ الراكبين من عربة الترام الغارقة].|أذيعت أمس مقابلة مع غواص حول كيفية إنقاذ الركاب من المركبات الغارقة.
Un entretien avec [le plongeur qui a sauvé les deux passagers du tramway englouti] a été diffusé hier.|Un entretien avec un plongeur sur le sauvetage de passagers de véhicules immergés a été diffusé hier.
Ayer se emitió una entrevista con [el buzo que rescató a los dos pasajeros del tranvía hundido].|Ayer se emitió una entrevista con un buzo sobre el rescate de pasajeros de vehículos sumergidos.

court
[The court’s only interpreter qualified in both Basque and Korean] asked for a recess.|An interpreter asked for a recess after the only hearing conducted in Korean.
طلب [مترجم المحكمة الوحيد المعتمد في اللغتين الباسكية والكورية] استراحة.|طلب مترجم استراحة بعد الجلسة الوحيدة التي عقدت بالكورية.
[La seule interprète du tribunal habilitée en basque et en coréen] a demandé une pause.|Une interprète a demandé une pause après la seule audience tenue en coréen.
[La única intérprete del tribunal acreditada en euskera y coreano] pidió un receso.|Una intérprete pidió un receso después de la única vista celebrada en coreano.

tunnel
The witness identified herself as [the engineer who signed the final safety certificate for the river tunnel].|The witness identified herself as an engineer familiar with safety certificates for tunnels.
قالت الشاهدة إنها [المهندسة التي وقعت شهادة السلامة النهائية لنفق النهر].|قالت الشاهدة إنها مهندسة على دراية بشهادات السلامة الخاصة بالأنفاق.
Le témoin a précisé être [l’ingénieure qui a signé le certificat de sécurité final du tunnel sous le fleuve].|Le témoin a précisé être une ingénieure qui connaît les certificats de sécurité des tunnels.
La testigo dijo ser [la ingeniera que firmó el certificado final de seguridad del túnel bajo el río].|La testigo dijo ser una ingeniera familiarizada con los certificados de seguridad de túneles.

marathon
We invited [the winner of last year’s island marathon] to speak.|We invited a runner to speak about the route of last year’s island marathon.
دعونا [الفائز بماراثون الجزيرة العام الماضي] لإلقاء كلمة.|دعونا عداء لإلقاء كلمة عن مسار ماراثون الجزيرة العام الماضي.
Nous avons invité [la gagnante du marathon de l’île de l’an dernier] à prendre la parole.|Nous avons invité une coureuse à parler du parcours du marathon de l’île de l’an dernier.
Invitamos a [la ganadora del maratón de la isla del año pasado] a dar una charla.|Invitamos a una corredora a dar una charla sobre el recorrido del maratón de la isla del año pasado.

glass
[The only technician in the district who can restore medieval stained glass] arrived early.|The technician who can restore stained glass arrived only a few minutes early.
وصل مبكرا [الفني الوحيد في المنطقة القادر على ترميم الزجاج المعشق من العصور الوسطى].|وصل الفني القادر على ترميم الزجاج المعشق مبكرا ببضع دقائق فقط.
[Le seul technicien du district capable de restaurer les vitraux médiévaux] est arrivé en avance.|Le technicien capable de restaurer les vitraux est arrivé avec seulement quelques minutes d’avance.
[El único técnico del distrito capaz de restaurar vidrieras medievales] llegó temprano.|El técnico capaz de restaurar vidrieras llegó con solo unos minutos de antelación.

garage
I spoke with [the mechanic who built the winning car in last year’s national rally].|I spoke with the mechanic who watched the winning car cross the finish line in last year’s national rally.
تحدثت مع [الميكانيكي الذي صنع السيارة الفائزة في الرالي الوطني العام الماضي].|تحدثت مع الميكانيكي الذي شاهد السيارة الفائزة تعبر خط النهاية في الرالي الوطني العام الماضي.
J’ai parlé [au mécanicien qui a construit la voiture gagnante du rallye national de l’an dernier].|J’ai parlé au mécanicien qui a vu la voiture gagnante franchir la ligne d’arrivée du rallye national de l’an dernier.
Hablé con [el mecánico que construyó el coche ganador del rally nacional del año pasado].|Hablé con el mecánico que vio al coche ganador cruzar la meta del rally nacional del año pasado.

theater
The manager hired [the composer who wrote the opening anthem for the city’s centenary].|The manager hired the musician who had heard the opening anthem at the city’s centenary celebrations.
عين المدير [الملحن الذي كتب نشيد افتتاح مئوية المدينة].|عين المدير الموسيقي الذي سمع نشيد الافتتاح في احتفالات مئوية المدينة.
Le directeur a engagé [la compositrice qui a écrit l’hymne d’ouverture du centenaire de la ville].|Le directeur a engagé la musicienne qui avait entendu l’hymne d’ouverture aux fêtes du centenaire de la ville.
El gerente contrató a [la compositora que escribió el himno inaugural del centenario de la ciudad].|El gerente contrató a la música que había escuchado el himno inaugural durante las fiestas del centenario de la ciudad.

bridge
[The photographer whose picture of the bridge won the national press award] called again.|The photographer who saw the award-winning picture of the bridge in a national newspaper called again.
اتصل مرة أخرى [المصور الذي فازت صورته للجسر بجائزة الصحافة الوطنية].|اتصل مرة أخرى المصور الذي شاهد صورة الجسر الفائزة بالجائزة في صحيفة وطنية.
[Le photographe dont le cliché du pont a remporté le prix national de la presse] a rappelé.|Le photographe qui a vu le cliché primé du pont dans un journal national a rappelé.
[El fotógrafo cuya imagen del puente ganó el premio nacional de prensa] volvió a llamar.|El fotógrafo que vio la imagen premiada del puente en un periódico nacional volvió a llamar.
"""
def examples():
    seen=set()
    for i,block in enumerate(dataset.strip().split('\n\n')):
        scenario,*lines=block.splitlines()
        assert len(lines)==4
        for lang,line in zip(languages,lines):
            pos,neg=line.split('|')
            a,b=pos.index('['),pos.index(']')-1
            for text,y in [(pos.replace('[','').replace(']',''),1),(neg,0)]:
                assert text not in seen and not any(w in text for w in '[]') and 0<=a<b<=len(pos)-2
                seen.add(text)
                yield dict(text=text,scenario=scenario,lang=lang,fold=i%4,hard=i>=16,label=y,gold=(a,b) if y else None)
def clf(x,y,c=1):
    return LogisticRegression(C=c,class_weight='balanced',max_iter=1000,random_state=74).fit(x,y)
stress="""
atlas
The editor who compiled the county’s first bilingual atlas called.|The editor who consulted the county’s first bilingual atlas called.
اتصل المحرر الذي أعد أول أطلس ثنائي اللغة للمقاطعة.|اتصل المحرر الذي راجع معلومة في أول أطلس ثنائي اللغة للمقاطعة.
La rédactrice qui a réalisé le premier atlas bilingue du département a appelé.|La rédactrice qui a consulté le premier atlas bilingue du département a appelé.
Llamó la editora que elaboró el primer atlas bilingüe de la provincia.|Llamó la editora que consultó el primer atlas bilingüe de la provincia.

mill
She was the last person to own the old mill before it closed.|She was one of the last people to visit the old mill before it closed.
كانت آخر من امتلك المطحنة القديمة قبل إغلاقها.|كانت من آخر من زار المطحنة القديمة قبل إغلاقها.
Elle était la dernière propriétaire du vieux moulin avant sa fermeture.|Elle était parmi les dernières personnes à visiter le vieux moulin avant sa fermeture.
Fue la última propietaria del viejo molino antes de su cierre.|Fue una de las últimas personas en visitar el viejo molino antes de su cierre.

park
A volunteer proposed the winning name for the new national park.|A volunteer applauded the winning name for the new national park.
اقترح متطوع الاسم الفائز للحديقة الوطنية الجديدة.|أعجب متطوع بالاسم الفائز للحديقة الوطنية الجديدة.
Un bénévole a proposé le nom retenu pour le nouveau parc national.|Un bénévole a applaudi le nom retenu pour le nouveau parc national.
Un voluntario propuso el nombre ganador del nuevo parque nacional.|Un voluntario aplaudió el nombre ganador del nuevo parque nacional.

island
He is the only dentist on the island with a night clinic.|He is a dentist on the only island with a night clinic.
هو طبيب الأسنان الوحيد في الجزيرة الذي يدير عيادة ليلية.|هو طبيب أسنان في الجزيرة الوحيدة التي تضم عيادة ليلية.
Il est le seul dentiste de l’île à tenir un cabinet de nuit.|Il est dentiste sur la seule île qui dispose d’un cabinet de nuit.
Es el único dentista de la isla con consulta nocturna.|Es dentista en la única isla con consulta nocturna.

river
The swimmer set the current record for crossing the river.|The swimmer knows the current record for crossing the river.
سجل السباح الرقم القياسي الحالي لعبور النهر.|يعرف السباح الرقم القياسي الحالي لعبور النهر.
La nageuse a établi le record actuel de traversée du fleuve.|La nageuse connaît le record actuel de traversée du fleuve.
La nadadora estableció el récord actual de cruce del río.|La nadadora conoce el récord actual de cruce del río.

union
The employee is the elected president of the regional railway union.|The employee voted for the president of the regional railway union.
الموظف هو الرئيس المنتخب لنقابة عمال السكك الحديدية في المنطقة.|صوت الموظف في انتخابات رئاسة نقابة عمال السكك الحديدية في المنطقة.
Le salarié est le président élu du syndicat régional des cheminots.|Le salarié a voté aux élections du président du syndicat régional des cheminots.
El empleado es el presidente electo del sindicato ferroviario regional.|El empleado votó en las elecciones del presidente del sindicato ferroviario regional.

planet
A student discovered the comet that now bears the university’s name.|A student observed the comet that now bears the university’s name.
اكتشف طالب المذنب الذي يحمل الآن اسم الجامعة.|رصد طالب المذنب الذي يحمل الآن اسم الجامعة.
Une étudiante a découvert la comète qui porte désormais le nom de l’université.|Une étudiante a observé la comète qui porte désormais le nom de l’université.
Una estudiante descubrió el cometa que ahora lleva el nombre de la universidad.|Una estudiante observó el cometa que ahora lleva el nombre de la universidad.

station
The passenger was the first person born in the new station.|The passenger was born near the first station on the new line.
كان الراكب أول شخص يولد في المحطة الجديدة.|ولد الراكب قرب أول محطة على الخط الجديد.
Le passager était la première personne née dans la nouvelle gare.|Le passager est né près de la première gare de la nouvelle ligne.
El pasajero fue la primera persona nacida en la nueva estación.|El pasajero nació cerca de la primera estación de la nueva línea.

garden
We hired the gardener who designed the palace maze.|We hired the gardener who visited the palace maze.
وظفنا البستاني الذي صمم متاهة القصر.|وظفنا البستاني الذي زار متاهة القصر.
Nous avons engagé le jardinier qui a conçu le labyrinthe du palais.|Nous avons engagé le jardinier qui a visité le labyrinthe du palais.
Contratamos al jardinero que diseñó el laberinto del palacio.|Contratamos al jardinero que visitó el laberinto del palacio.

newspaper
She is the only reporter assigned to the district court.|She is a reporter assigned to the only court in the district.
هي الصحفية الوحيدة المكلفة بتغطية أخبار محكمة المنطقة.|هي صحفية مكلفة بتغطية أخبار المحكمة الوحيدة في المنطقة.
Elle est la seule journaliste affectée au tribunal du district.|Elle est journaliste au seul tribunal du district.
Es la única periodista asignada al tribunal del distrito.|Es periodista asignada al único tribunal del distrito.

coin
The artist engraved the design on the country’s centenary coin.|The artist admired the design on the country’s centenary coin.
نقش الفنان التصميم على العملة التذكارية لمئوية البلاد.|أعجب الفنان بالتصميم على العملة التذكارية لمئوية البلاد.
L’artiste a gravé le motif de la pièce du centenaire du pays.|L’artiste a admiré le motif de la pièce du centenaire du pays.
El artista grabó el diseño de la moneda del centenario del país.|El artista admiró el diseño de la moneda del centenario del país.

concert
He was the soloist at the orchestra’s final concert before the fire.|He was in the audience at the orchestra’s final concert before the fire.
كان العازف المنفرد في آخر حفل للأوركسترا قبل الحريق.|كان من الحاضرين في آخر حفل للأوركسترا قبل الحريق.
Il était soliste au dernier concert de l’orchestre avant l’incendie.|Il était dans le public au dernier concert de l’orchestre avant l’incendie.
Fue el solista en el último concierto de la orquesta antes del incendio.|Estuvo entre el público en el último concierto de la orquesta antes del incendio.
"""
def new_rows():
    for block in stress.strip().split('\n\n'):
        name,*lines=block.splitlines()
        for lang,line in zip(languages,lines,strict=True):
            pos,neg=line.split('|')
            for t,y in ((pos,1),(neg,0)):
                yield dict(text=t,label=y,lang=lang,scenario=name)
def features(enc,ds):
    for d in ds:
        d['off'],x=encode(enc,d['text'])
        if not len(x):raise ValueError('Empty sentence')
        x=normalize(x.astype(np.float32))
        d['vec']=x.mean(0)
        d['x']=np.column_stack((x,np.tile(d['vec'],(len(x),1))))
def score(train,test):
    y=[d['label'] for d in train]
    vec=TfidfVectorizer(analyzer='char',ngram_range=(3,5),sublinear_tf=True)
    ng=clf(vec.fit_transform(d['text'] for d in train),y)
    a=normalize(np.stack([d['vec'] for d in train]))
    b=normalize(np.stack([d['vec'] for d in test]))
    sent=clf(a,y,10)
    diff=a[::2]-a[1::2]
    rank=clf(np.vstack([diff,-diff]),[1]*len(diff)+[0]*len(diff),10)
    target=[]
    for d in train:
        start,end=d['gold'] or (0,0)
        off=d['off']
        target.extend(((off[:,0]<end)&(off[:,1]>start)).astype(int))
    tok=clf(np.vstack([d['x'] for d in train]),target)
    return {'ngrams':ng.decision_function(vec.transform([d['text'] for d in test])),
        'sentence':sent.decision_function(b),'pair_trained':rank.decision_function(b-a.mean(axis=0)),
        'token_max':np.array([tok.decision_function(d['x']).max() for d in test])}
def assess(ds,thresholds):
    report={}
    for name,t in thresholds.items():
        x=np.array([d['score'][name] for d in ds])
        p=x[::2];n=x[1::2]
        def metrics(c):
            return dict(tp=int(sum(p>c)),fp=int(sum(n>c)),tn=int(sum(n<=c)),fn=int(sum(p<=c)),
                both_correct=int(sum((p>c)&(n<=c))),accuracy=float(((p>c).sum()+(n<=c).sum())/len(x)))
        report[name]=dict(pairs=len(p),ranked=int(sum(p>n)),tied=int(sum(p==n)),default=metrics(0.),calibrated=metrics(t))
    return report
def attach(ds,pred):
    for i,d in enumerate(ds):d['score']={m:float(v[i]) for m,v in pred.items()}
from sklearn.metrics import roc_auc_score
def pairscores(t,v):
    a=normalize(np.stack([d['vec'] for d in t]))
    b=normalize(np.stack([d['vec'] for d in v]))
    assert all(x['label']==1 and y['label']==0 and (x['lang'],x['scenario'])==(y['lang'],y['scenario']) for x,y in zip(t[::2],t[1::2]))
    diff=a[::2]-a[1::2]
    return clf(np.vstack([diff,-diff]),[1]*len(diff)+[0]*len(diff),10).decision_function(b-a.mean(axis=0))
def cut(x):
    x=np.array(x)
    return float(max(np.r_[0.,np.nextafter(x.min(),-np.inf),np.unique(x)],key=lambda t:(int((x[::2]>t).sum()+(x[1::2]<=t).sum()),-abs(t))))
def outcomes(x,c):
    y=np.array(x)>c
    a,b=y[::2],y[1::2]
    return dict(tp=int(a.sum()),fp=int(b.sum()),tn=int((~b).sum()),fn=int((~a).sum()),
                both_correct=int((a&~b).sum()),both_flagged=int((a&b).sum()),neither_flagged=int((~a&~b).sum()),reversed=int((~a&b).sum()),
                accuracy=float((a.sum()+(~b).sum())/len(y)))
def diagnostics(ds,x):
    x=np.array(x)
    p,n=x[::2],x[1::2]
    categories={}
    for i,a in enumerate(ds[::2]):
        for j,b in enumerate(ds[1::2]):
            if i==j:key='matched'
            elif a['scenario']==b['scenario']:continue
            elif a['lang']==b['lang']:key='different_scenario_same_language'
            else:key='different_scenario_different_language'
            categories.setdefault(key,[]).append(float(p[i]>n[j])+.5*float(p[i]==n[j]))
    return dict(auc=float(roc_auc_score([d['label'] for d in ds],x)),
        ranking={k:dict(comparisons=len(v),fraction=float(np.mean(v))) for k,v in categories.items()},
        optimistic_single_cut_ceiling=outcomes(x,cut(x)),default=outcomes(x,0.),
        median_matched_margin=float(np.median(p-n)),pair_midpoint_sd=float(np.std((p+n)/2)))
def main():
    train=list(examples());test=list(new_rows())
    assert len(train)==160 and len(test)==96
    assert not {d['scenario'] for d in train}&{d['scenario'] for d in test}
    enc=Encoder(ROOT/'assets','minilm',2,legacy_tokenizer=False)
    features(enc,train);features(enc,test)
    scores=score(train,test)
    x=scores['pair_trained']
    keys=[d['scenario'] for d in test[::8]]
    assert len(set(keys))==12
    report=dict(scope='Previously inspected D4. Synthetic, 12 scenario clusters. Cross-comparisons correlated. Optimistic ceiling uses all D4 labels for diagnosis only. No span evaluation.',
        design='Locked D3 model or D3 plus 11 D4 scenarios. Each D4 scenario including all translations kept together. For adaptation, calibration is by inner leave-one-scenario-out on the other 11. Each test sentence scored independently.',
        data_sha256=hashlib.sha256((dataset+stress).encode()).hexdigest(),
        original={m:diagnostics(test,v) for m,v in scores.items()},by_language={},folds={})
    for lang in languages:
        ids=[i for i,d in enumerate(test) if d['lang']==lang]
        report['by_language'][lang]=diagnostics([test[i] for i in ids],x[ids])
    ref=outcomes(x,-.6022354960441589)
    report['original_pair_calibrated']=ref
    report['replay_matches']=bool(ref['tp']==45 and ref['fp']==37 and ref['both_correct']==8 and (x[::2]>x[1::2]).sum()==42)
    print('D4 paired replay matched',report['replay_matches'])
    for name,r in report['original'].items():
        print(name,'matched %.1f%% cross-scenario same language %.1f%% best in-sample single cutoff %.1f%%'%
          (100*r['ranking']['matched']['fraction'],100*r['ranking']['different_scenario_same_language']['fraction'],100*r['optimistic_single_cut_ceiling']['accuracy']))
    pooled={}
    for i,k in enumerate(keys):
        keep=np.array([d['scenario']!=k for d in test])
        other=[d for d in test if d['scenario']!=k]
        val=[d for d in test if d['scenario']==k]
        assert len(val)==8 and len(other)==88
        oof=np.zeros(len(other))
        for inner in keys:
            if inner==k:continue
            idx=np.array([d['scenario']==inner for d in other])
            oof[idx]=pairscores(train+[d for d in other if d['scenario']!=inner],[d for d in other if d['scenario']==inner])
        new=pairscores(train+other,val)
        arms={'threshold_only':x[~keep]-cut(x[keep]),'refit_default':new,'refit_nested':new-cut(oof)}
        report['folds'][k]={}
        for name,v in arms.items():
            report['folds'][k][name]=outcomes(v,0.)
            pooled.setdefault(name,[]).extend(v.tolist())
    report['held_scenario_out']={k:outcomes(v,0.) for k,v in pooled.items()}
    for k,r in report['held_scenario_out'].items():
        print(k,'%.2f%% accuracy'%(100*r['accuracy']),'false alarms',r['fp'],'/48 misses',r['fn'],'/48 both correct',r['both_correct'],'/48')
    payload=json.dumps(report,indent=2,allow_nan=False)
    fd,path=tempfile.mkstemp(prefix='veil-74d5-',suffix='.json',dir=Path.home()/'Downloads')
    with os.fdopen(fd,'w') as f:f.write(payload+'\n')
    print('Aggregate report',path)
if __name__=='__main__':main()
PY
