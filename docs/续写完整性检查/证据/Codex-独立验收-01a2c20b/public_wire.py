from audit import *
folder=Path(__file__).parent
for mode in ['on','off','before']:
 base=back if mode!='before' else b/'backend'
 tag='wire-'+mode
 e=env(tag,base,mode=='on'); dest=folder/tag;dest.mkdir()
 e['QA_RESULTS']=str(dest)
 file=base/'tests/test_qa_public_wire.py'
 shutil.copyfile(folder/'probe_public_wire.py',file)
 args=[py,'-m','pytest','-q','-s','--tb=short','--junitxml',q/(tag+'.xml'),file]
 run(tag,args,base,e)

