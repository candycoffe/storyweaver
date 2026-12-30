"""Only-preview control: replay each original browser chapter from its own isolated pre-preview DB."""
import argparse,json,sys,tempfile,shutil,os,sqlite3,hashlib,threading,gc
from pathlib import Path
from contextlib import closing
from eval_completeness_baseline import setup,write

def main():
    a=argparse.ArgumentParser();a.add_argument('--source',required=True,type=Path);a.add_argument('--history',required=True,type=Path)
    a.add_argument('--snapshots',required=True,type=Path);a.add_argument('--output',required=True,type=Path);a.add_argument('--checks',default='false');args=a.parse_args()
    if 'weaver-preview-' not in args.snapshots.resolve().name:raise ValueError("not a synthetic test snapshot folder")
    events=[json.loads(row) for row in args.history.read_text('utf8').splitlines()]
    runs=[x for x in events if x.get("kind")=="http" and x.get("database_snapshot")];assert len(runs)==8
    args.output.mkdir(exist_ok=False,parents=True)
    with tempfile.TemporaryDirectory(prefix="weaver-preview-measure-") as tmp:
        meta=setup(args.source,tmp,args.checks)
        from app.config import get_settings
        cfg=get_settings()
        db_path=Path(tmp)/'weaver-preview-local.db';cfg.database_url='sqlite:///'+db_path.as_posix()
        os.environ['STORYWEAVER_DATABASE_URL']=cfg.database_url
        # Default DB import after settings are ready, so background streaming sees same per-chapter state.
        from app.db import engine,SessionLocal
        from sqlalchemy import event
        handles=[]
        @event.listens_for(engine,"connect")
        def register_sqlite_handle(raw,record):handles.append(raw)
        from app.main import app
        from fastapi.testclient import TestClient
        from eval_completeness_journey_capture import install
        os.environ.update(SW_METRIC_BACKEND=str(args.source),SW_METRIC_EVID=str(args.output))
        os.environ['SW_METRIC_REPLAY']=str(args.history)
        install()
        client=TestClient(app);rows=[];snapshots=[]
        for x in runs:
            q=x['request']
            assert q['preview'] is True and not q.get('ledger_patch')
            source=args.snapshots/x['database_snapshot']
            assert source.parent.resolve()==args.snapshots.resolve()
            engine.dispose()
            with closing(sqlite3.connect('file:'+source.resolve().as_posix()+'?mode=ro',uri=True)) as src, closing(sqlite3.connect(db_path)) as dst:
                assert src.execute('select title from projects').fetchall()==[('匿名工程样本：第八盏灯（非真实作品）',)]
                nodeid=x["path"].split("/")[-2]
                assert src.execute("select count(*) from nodes where id=?",(nodeid,)).fetchone()==(1,)
                snapshots.append(dict(order=len(snapshots)+1,http_id=x["http_id"],snapshot=x["database_snapshot"],snapshot_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),target_node=nodeid,request_sha256=hashlib.sha256(json.dumps(q,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()))
                src.backup(dst)
            r=client.post(x['path'],json=q);ev=[json.loads(line[5:].strip()) for line in r.text.splitlines() if line.startswith('data:') and line[5:].strip().startswith('{')]
            rows.append(dict(path=x['path'],baseline_http=x['http_id'],status=r.status_code,received=len(ev),last=ev[-1] if ev else None))
            print(len(rows),r.status_code,len(ev),flush=True)
        assert len(rows)==8 and all(x["status"]==200 and x["last"] and x["last"].get("type")=="done" for x in rows)
        write(args.output/'preview-responses.json',rows);write(args.output/'same-snapshot-identity.json',snapshots)
        client.close()
        for worker in threading.enumerate():
            if worker.name.startswith("content-stream-"):worker.join(timeout=3);assert not worker.is_alive()
        engine.dispose()
        for handle in handles:
            try:handle.close()
            except sqlite3.ProgrammingError:pass
        handles.clear();gc.collect()
if __name__=='__main__':main()
