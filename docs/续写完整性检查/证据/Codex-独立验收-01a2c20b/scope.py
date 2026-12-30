from audit import *
folder=Path(__file__).parent
for mode in ['on','off','before']:
 base=b/'backend' if mode=='before' else back
 tag='scope-'+mode; e=env(tag,base,mode=='on'); dest=folder/tag;dest.mkdir()
 e['QA_RESULTS']=str(dest)
 if mode=='before':
  shutil.copyfile(folder/'probe_extra.py',base/'tests/test_qa_independent.py')
 source=(folder/'probe_scope.py').read_text('utf8')
 if mode=='before':source=source.replace('from app.llm import context_pack,continuation_checks','from app.llm import context_pack')
 file=base/'tests/test_qa_scope.py'
 file.write_text(source,'utf8')
 args=[py,'-m','pytest','-q','-s','--tb=short','--junitxml',q/(tag+'.xml'),file]
 if mode!='on':args+=['-k','not fallback']
 run(tag,args,base,e)

