from pathlib import Path
import ast,json
r=Path(r"C:\Users\22284\AppData\Local\Temp\storyweaver-completeness-independent-beab6457fe6e496a9d679d565370f61d-r3")/"actual"; formal=Path(r"D:\故事编织机");man=json.loads((formal/"docs/续写完整性检查/物件归属复验整改交付清单.json").read_text(encoding="utf-8-sig"))
py_files=[];issues=[]
for x in man["product_and_test_targets"]:
 p=x["path"];f=r/p
 if f.suffix==".py":
  text=f.read_text(encoding="utf-8-sig")
  ast.parse(text,filename=p)
  py_files.append(p)
  for i,l in enumerate(text.splitlines(),1):
   if l.rstrip(" \t")!=l:issues.append({"path":p,"line":i,"kind":"trailing_space"})
  if text.endswith("\n\n"):issues.append({"path":p,"kind":"blank_line_at_eof"})
print(json.dumps({"target_count":len(man["product_and_test_targets"]),"python_ast_ok":len(py_files),"whitespace_review":issues},ensure_ascii=False,indent=2))

