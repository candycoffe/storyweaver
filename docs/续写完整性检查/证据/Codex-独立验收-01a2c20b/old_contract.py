from audit import *
import xml.etree.ElementTree as ET
def named(file,failed=False):
 return {'tests/'+x.get('classname').split('.')[1]+'.py::'+x.get('name') for x in ET.parse(file).findall('.//testcase') if not failed or x.find('failure') is not None}
def failed(file):return named(file,True)
red=failed(q/'on.xml')
assert red==failed(r/'R3/full-on.xml') and len(red)==9 and red<=named(q/'off.xml') and not failed(q/'off.xml')
base=b/'backend'
for node in sorted(red):
 f=node.split('::')[0]
 assert sha(base/f)==sha(back/f)==sha(root/'backend'/f)
 print(node,sha(back/f),flush=True)
label='c05-before'
if not (q/(label+'.xml')).exists():
 rc=run(label,[py,'-m','pytest','-q','-rs','--tb=short','-p','no:cacheprovider','--junitxml',q/(label+'.xml'),*sorted(red)],base,env(label,base))
assert named(q/(label+'.xml'))==red and not failed(q/(label+'.xml'))
assert sha(b/'e2e/specs/content-policy-preview.cjs')==sha(a/'e2e/specs/content-policy-preview.cjs')
print('before 9; off 9; on 9 failures identical to archived JUnit')
