from audit import *
import _winapi
src=root/'frontend/node_modules';dst=m/'node_modules'
count=0
for path,dirs,files in os.walk(src):
 f=Path(path)
 out=dst/f.relative_to(src)
 for name in dirs[:]:
  p=f/name
  if name in ['.vite','.vitest','.vite-temp','.tmp','.cache','.bin','.vitest-cache']:dirs.remove(name)
  elif p.is_junction() or p.is_symlink():
   target=dst/p.resolve().relative_to(src)
   x=out/name; dirs.remove(name)
   assert target.exists() and target.resolve().is_relative_to(dst) and x.parent.resolve().is_relative_to(dst)
   if not x.is_junction():
    try:_winapi.CreateJunction(str(target),str(x))
    except Exception:print(x,target);raise
   assert x.resolve()==target.resolve()
   count+=1
print(count)
