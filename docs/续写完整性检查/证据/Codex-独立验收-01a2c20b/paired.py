from audit import *
folder=Path(__file__).parent
for mode in ['on','off','before']:
 base=b/'backend' if mode=='before' else back
 tag='paired-'+mode; e=env(tag,base,mode=='on'); dest=folder/tag;dest.mkdir()
 e['QA_RESULTS']=str(dest)
 file=base/'tests/test_qa_pair.py'
 shutil.copyfile(folder/'probe_increment.py',file)
 args=[py,'-m','pytest','-q','-s','--tb=short','--junitxml',q/(tag+'.xml'),file]
 if mode=='on':
  fixed=(folder/'probe_scope.py').read_text('utf8').replace('context_pack,continuation_checks','continuation_fit,continuation_checks').replace("context_pack,'pack'","continuation_fit,'pack'")
  file=base/'tests/test_qa_scope_corrected.py'
  file.write_text(fixed,'utf8')
  args+=[file]
 run(tag,args,base,e)

