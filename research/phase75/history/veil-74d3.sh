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
"""Synthetic indirect-description feasibility study. Fictional examples, unreviewed proxy labels."""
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
def evaluate(ds,key):
    c=Counter()
    for d in ds:
        yes=d['label'];guess=d[key]>=.5
        c['tp' if yes and guess else 'fn' if yes else 'fp' if guess else 'tn']+=1
    for i in range(0,len(ds),2):
        x,y=ds[i:i+2]
        assert x['scenario']==y['scenario'] and x['lang']==y['lang'] and x['label']==1 and not y['label']
        c['pairs']+=1;c['both_correct']+=int(x[key]>=.5>y[key])
        c['higher_positive_score']+=int(x[key]>y[key])
    c['accuracy']=(c['tp']+c['tn'])/len(ds)
    return c
def span_stats(ds):
    c=Counter()
    for d in ds:
        m=np.zeros(len(d['text']),bool);p=m.copy()
        if d['gold']:m[slice(*d['gold'])]=True
        if d['span']:p[slice(*d['span'])]=True
        c.update(tp=int((m&p).sum()),fp=int((~m&p).sum()),fn=int((m&~p).sum()))
        if d['label']:
            c.update(positive=1,exact=int(d['gold']==d['span']),complete=int(not (m&~p).any()))
        else:c.update(negative=1,negative_flagged=int(p.any()))
    c['character_f1']=2*c['tp']/max(1,2*c['tp']+c['fp']+c['fn'])
    return c
def summary(ds):
    return {**{k:evaluate(ds,k) for k in ('length','ngrams','sentence','token')},'one_span':span_stats(ds)}
def main():
    ds=list(examples())
    assert len(ds)==160
    enc=Encoder(ROOT/'assets','minilm',2,legacy_tokenizer=False)
    for d in ds:
        off,x=encode(enc,d['text'])
        if not len(off):raise ValueError('No tokens')
        x=normalize(x.astype(np.float32))
        d['vec']=x.mean(0);d['offsets']=off
        d['tokens']=np.column_stack((x,np.tile(d['vec'],(len(x),1))))
        a,b=d['gold'] or (0,0)
        d['target']=((off[:,0]<b)&(off[:,1]>a)).astype(int)
    for fold in range(4):
        train=[d for d in ds if d['fold']!=fold]
        test=[d for d in ds if d['fold']==fold]
        assert not {d['scenario'] for d in train}&{d['scenario'] for d in test}
        y=[d['label'] for d in train]
        vec=TfidfVectorizer(analyzer='char',ngram_range=(3,5),sublinear_tf=True)
        ngram=clf(vec.fit_transform(d['text'] for d in train),y)
        sent=clf(normalize(np.stack([d['vec'] for d in train])),y,10)
        token=clf(np.vstack([d['tokens'] for d in train]),np.concatenate([d['target'] for d in train]),1)
        for lang in languages:
            fit=[d for d in train if d['lang']==lang]
            length=clf([[len(d['text'])] for d in fit],[d['label'] for d in fit])
            for d in test:
                if d['lang']!=lang:continue
                d['length']=length.predict_proba([[len(d['text'])]])[0,1]
                d['ngrams']=ngram.predict_proba(vec.transform([d['text']]))[0,1]
                d['sentence']=sent.predict_proba(normalize(d['vec'][None,:]))[0,1]
                score=token.decision_function(d['tokens'])
                d['token']=float(np.max(score)>0)
                # Best single contiguous interval by sum of positive and negative token logits.
                pref=np.r_[0.,np.cumsum(score)]
                lo=0;best=(0.,0,0)
                for hi in range(1,len(pref)):
                    if pref[hi]-pref[lo]>best[0]:best=(pref[hi]-pref[lo],lo,hi)
                    if pref[hi]<pref[lo]:lo=hi
                v,i,j=best;o=d['offsets']
                d['span']=(int(o[i,0]),int(o[j-1,1])) if v>0 else None
        print('Completed scenario fold',fold+1)
    report=dict(scope='20 authored fictional scenarios in four languages, paired contrasts. Proxy labels, no human validation. 4-fold out-of-fold predictions grouped across translations. 16 easy and 4 harder families. No production use.',
        design='Length by language, character 3-5 grams, mean normalized embeddings and token logistic regression. Token flags any strictly positive logit, span maximizes summed logits. Fixed 0.5 thresholds. One possible span per sentence.',
        dataset_sha256=hashlib.sha256(dataset.encode()).hexdigest(),overall=summary(ds),hard=summary([d for d in ds if d['hard']]),
        languages={l:summary([d for d in ds if d['lang']==l]) for l in languages},
        scenarios={s:summary([d for d in ds if d['scenario']==s]) for s in sorted({d['scenario'] for d in ds})})
    for k in ('overall','hard'):
        print(k, {m:round(v['accuracy'],3) for m,v in report[k].items() if 'accuracy' in v},dict(report[k]['one_span']))
    payload=json.dumps(report,indent=2,allow_nan=False)
    fd,path=tempfile.mkstemp(prefix='veil-74d3-',suffix='.json',dir=Path.home()/'Downloads')
    with os.fdopen(fd,'w') as f:f.write(payload+'\n')
    print('Aggregate report',path)
if __name__=='__main__':main()
PY
