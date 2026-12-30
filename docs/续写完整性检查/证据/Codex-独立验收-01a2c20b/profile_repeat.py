"""Second C04 set. Same inputs, warmups, crossover and estimators. Observe existing calls only."""
from audit import *
if len(sys.argv)==1:
    f=Path(__file__).resolve()
    assert not run('pairs-observed',[py,f,'--source',back,'--output',m/'pairs-observed'])
else:
    import eval_completeness_perf as perf
    orig=perf.Clock.install
    def install(clk):
        orig(clk)
        clk.apply('app.services.continuation_flow',[('input_snapshot','snapshot'),('verify_input_snapshot','verify')])
        clk.apply('app.llm.continuation_checks',[('_mark_ranges','classify')])
    perf.Clock.install=install
    perf.main()
