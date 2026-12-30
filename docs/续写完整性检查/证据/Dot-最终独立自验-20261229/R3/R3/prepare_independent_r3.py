from pathlib import Path
import shutil,os,stat,hashlib
old=Path(r"C:\Users\22284\AppData\Local\Temp\storyweaver-completeness-independent-beab6457fe6e496a9d679d565370f61d")
r2=Path(r"C:\Users\22284\AppData\Local\Temp\storyweaver-completeness-independent-beab6457fe6e496a9d679d565370f61d-r2")
new=Path(__file__).resolve().parent
assert new.name.endswith("-r3")
def safe(p):return not p.is_symlink() and not getattr(p.stat(follow_symlinks=False),"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT
for part in ("frontend","e2e"):
    source=old/"actual"/part/"node_modules"
    packages=[p for p in source.iterdir() if p.is_dir() and not p.name.startswith(".")]
    target=new/"actual"/part/"node_modules"
    target.mkdir(parents=True,exist_ok=False)
    for p in packages:
        assert safe(p)
        for here,ds,fs in os.walk(p,followlinks=False):
            assert all(safe(Path(here)/n) for n in ds+fs)
        shutil.copytree(p,target/p.name)
    print(part,len(packages),"ordinary dependency dirs",flush=True)
dest=new/"independent-tests";dest.mkdir()
for source in sorted((r2/"independent-tests").glob("test_*.py")):
    assert safe(source)
    shutil.copyfile(source,dest/source.name)
    assert source.read_bytes()==(dest/source.name).read_bytes()
    print(source.name,hashlib.sha256(source.read_bytes()).hexdigest(),flush=True)
shutil.copytree(old/"guard",new/"guard")
print("Prepared R3 ordinary dependencies and six independent tests; no product source yet.")

