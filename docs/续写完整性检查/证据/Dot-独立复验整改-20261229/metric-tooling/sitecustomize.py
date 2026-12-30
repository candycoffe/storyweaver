import os,runpy,sys
from pathlib import Path
guard=Path(os.environ['SW_NET_GUARD_SCRIPT']);assert guard.name=='sitecustomize.py' and guard.parent.name=='guard'
runpy.run_path(str(guard))
if os.environ.get('STORYWEAVER_LLM_PROVIDER')=='fake' and ('sw-e2e-' in os.environ.get('STORYWEAVER_DATABASE_URL','') or 'weaver-preview-' in os.environ.get('STORYWEAVER_DATABASE_URL','')):
    sys.path.insert(0,os.environ['SW_METRIC_BACKEND'])
    sys.path.insert(0,os.environ['SW_METRIC_SCRIPTS'])
    try:
        from eval_completeness_journey_capture import install
        install()
    except BaseException as e:
        import traceback
        traceback.print_exc()
        os._exit(86)
