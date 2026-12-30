from audit import *
folder=Path(__file__).parent
for mode in ['on','off']:
 tag='extra-'+mode
 e=env(tag,back,mode=='on'); dest=folder/tag;dest.mkdir()
 e['QA_RESULTS']=str(dest)
 file=back/'tests/test_qa_independent.py'
 shutil.copyfile(folder/'probe_extra.py',file)
 args=[py,'-m','pytest','-q','-s','--tb=short','--junitxml',q/(tag+'.xml'),file]
 if mode=='off':args+=['-k','adopt']
 run(tag,args,back,e)
for mode in ['before','off']:
 run('aggregate-'+mode,[py,scripts/'eval_completeness_aggregate.py','--journey',m/('journey-'+mode),m/'journey-on','--preview',m/('preview-'+mode),m/'preview-on','--cases',m/f'B-{mode}-C03-conditions',m/'B-on-C03-conditions','--out',m/f'aggregate-{mode}.json'])

