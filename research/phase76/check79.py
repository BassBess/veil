"""Local desktop profile smoke tests. Uses only disposable storage and fictional text."""
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'engines/python'))
from veil_engine import preview_service as service
from veil_engine import language_pack as pack
from veil_engine.components import EngineError

def exercise(engine):
    def call(action, **kw):
        return engine.dispatch(dict(action=action, **kw))
    status = call('status')
    root = engine.store.root
    assert not status['models'] and not status['profiles'] and not status['active_profile']
    assert not status['tracer_pack']['ready']
    def doc(lang):
        return dict(status['profile_template'], languages=[lang], name='Test '+lang, steps=[
            dict(component=n,capability=c) for n,c in [
                (pack.KEY,'span_detection'),('contextual-regions','candidate_generation'),
                ('contextual-linear','contextual_classification'),('taxonomy-aware','detection_fusion'),
                ('veil-ranking','entity_ranking')]])
    try:
        with engine.profiles.preload(doc('fr')):
            raise AssertionError('Missing package accepted')
    except EngineError:
        pass
    assert not call('status')['active_profile']
    pack.install(engine.store, True, lambda:None, lambda *args:None)
    assert call('status')['tracer_pack']['ready'] and not call('status')['active_profile']
    for lang, text in [('en','Please contact Robin at '),('fr','Écrivez à Robin sur '),('es','Escríbele a Robin a ')]:
        prev=call('status')['active_profile']
        profile=call('profile_save',profile=doc(lang))
        assert call('status')['active_profile']==prev
        call('profile_activate',id=profile['id'])
        address='robin@example.org'
        result=call('detect',language=lang,text=text+address,entities=['EMAIL_ADDRESS'])
        assert any(x['text']==address and x['entity_type']=='EMAIL_ADDRESS' for x in result['detections']),lang
        print(lang,'activation and email offsets OK')
    prefix = 'El informe describe un día tranquilo. ' * 850
    address = 'robin@example.org'
    result = call('detect', language='es', text=prefix + address, entities=['EMAIL_ADDRESS'])
    assert engine.last_run['complete']
    assert any(m['component'] == pack.KEY and m['model_calls'] == 1
               for m in engine.last_run['metrics']), 'Tracer did not run'
    assert any(x['text'] == address and x['start'] == len(prefix)
               and x['end'] == len(prefix) + len(address)
               for x in result['detections']), 'Missing email at the end of the long document'
    print('Long Spanish scan and end-of-document offsets OK')
def restored(engine):
    status=engine.dispatch({'action':'status'})
    assert len(status['profiles'])==3 and engine.profiles.get(status['active_profile'])['languages']==['es']
    print('Persistence OK')
def run():
    with tempfile.TemporaryDirectory() as td:
        root=Path(td)
        (root/'preview77.enabled').touch()
        for operation in (exercise,restored):
            with patch.object(service,'serve_requests',operation):
                service.serve(root)
if __name__=='__main__':
    run()
