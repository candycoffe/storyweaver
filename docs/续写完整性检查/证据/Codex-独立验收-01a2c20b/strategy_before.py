from audit import *
import xml.etree.ElementTree as ET
base=b/'backend'
def rows(tag):
 return {(t.get('classname'),t.get('name')):len(t) for t in ET.parse(q/(tag+'.xml')).findall('.//testcase')}
for name in ['legacy','shadow']:
 tag=name+'-before'
 files=[x for x in j(doc/f'证据/Dot-实施自测-20261229/backend-{name}-final04freeze-command.json')['arguments'] if re.fullmatch('tests/test_\\w+.py',x)]
 assert files and all(sha(base/f)==sha(back/f) for f in files)
 cmd=[py,'-m','pytest','-q','-rs','--tb=short','-p','no:cacheprovider','--junitxml',q/(tag+'.xml'),'-m','not perf',*sorted(set(files))]
 assert not run(tag,cmd,base,env(tag,base,False,name))
 assert rows(tag)==rows(name)==rows(name+'0')
 print(tag,len(rows(tag)))
