from audit import *
out=Path(__file__).parent
target=back/'tests/test_qa_history_context.py'
shutil.copyfile(out/'probe_history_context.py',target)
tag='history-context'
e=env(tag,back,True)
dest=out/tag;dest.mkdir()
e['QA_RESULTS']=str(dest)
run(tag,[py,'-m','pytest','-q','--tb=short','-s','--junitxml',q/(tag+'.xml'),target],back,e)
s=r/'public-freeze/completeness-public-supplement'
assert not run('exact-serialization',[py,scripts/'eval_completeness_budget.py','--source',back,'--inputs',s/'inputs.json','--judgments',s/'judgments.json','--observations',m/('B-on-'+s.name),'--output',m/'B-budget-exact-serialized.json'])
assert not run('assess',[py,scripts/'eval_completeness_assess.py','--base',r/'public-freeze','--final',m,'--output',m/'B-assessment.json'])
for mode in ('default','candidate-off','candidate-on','legacy-off','legacy-on','shadow-off','shadow-on'):
 strategy=mode.split('-')[0]
 e=env('info-'+mode,back,mode.endswith('on'),strategy)
 if mode=='default':
  e.pop('STORYWEAVER_CONTINUATION_CHECKS')
  e.pop('STORYWEAVER_CONTINUATION_STRATEGY')
 check="""import socket,sys,pytest,app,os
from app.config import get_settings
from app.services.continuation_flow import enabled
from importlib.metadata import version
s=get_settings()
print('entry',app.__file__)
print('python',sys.version,'pytest',pytest.__version__,'fastapi',version('fastapi'),'SQLAlchemy',version('SQLAlchemy'))
print('provider',s.llm_provider,s.llm_model,'strategy',s.continuation_strategy,'checks',s.continuation_checks,'actual enhanced',enabled(),'budget',s.context_budget_chars,s.context_total_budget_chars,'windows',s.content_model_windows,'output',s.max_output_tokens)
assert s.llm_provider=='fake' and s.database_url.startswith('sqlite:///') and not os.path.exists('.env')
try:socket.getaddrinfo('forbidden.invalid',443)
except OSError as ex:assert 'prohibits' in str(ex); print('DNS guard ok')
else:raise AssertionError()
"""
 assert not run('info-'+mode,[py,'-c',check],back,e)
assert not run('node-version',['node','-v'])


