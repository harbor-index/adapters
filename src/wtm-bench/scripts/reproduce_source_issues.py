"""Reproduce source inconsistencies with actual native execution and adapter scoring."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys
from unittest.mock import patch


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--upstream-dir',type=Path,required=True)
    p.add_argument('--output-dir',type=Path,required=True)
    args=p.parse_args();upstream=args.upstream_dir.resolve();output=args.output_dir.resolve()
    output.mkdir(parents=True,exist_ok=True)
    sys.path[:0]=[str(upstream),str(upstream/'grader')]
    import benchmark
    import openpyxl
    import pyarrow.parquet as pq
    import wtm_bench.adapter as adapter
    from wtm_bench.scoring import grade_workbook,score_rollout
    from grader.scorer_v2 import compute_reward
    rows=pq.read_table(upstream/'data/Backward_EnronFuse_v3/enronfuse_150_test.parquet').to_pylist()
    report={'upstream_commit':adapter.UPSTREAM_COMMIT,'dataset_revision':adapter.DATASET_REVISION,'issues':[]}
    for tid in ['2183','2284','1419','1322','1682']:
        task='Backward_EnronFuse.'+tid
        row=next(r for r in rows if r['extra_info']['task']==task)
        info=row['extra_info'];initial=upstream/info['initial_filepath'];target=upstream/info['gt_filepath']
        ops=json.loads((adapter.PACKAGE/'oracles'/f'wtm-bench-{tid}.json').read_text(encoding='utf8'))
        codes=[code.replace("'/solution'",repr(str(adapter.TEMPLATE/'solution'))) for code in ops['codes']]
        responses=[{'choices':[{'message':{'role':'assistant','content':'','tool_calls':[
            {'id':f'call-{i}','type':'function','function':{'name':'excel_execute_python','arguments':json.dumps({'code':code})}}]}}]}
                   for i,code in enumerate(codes)]
        responses.append({'choices':[{'message':{'role':'assistant','content':'Done'}}]})
        with patch.object(benchmark,'chat_completion',side_effect=responses):
            native=benchmark.run_task(None,'offline-scripted',tid,row,str(output/'work'),str(output/'native'),max_turns=20)
        statuses=[m['success'] for m in native['messages'] if m['role']=='tool']
        generated=Path(native['generated_filepath']) if native['generated_filepath'] else output/'absent.xlsx'
        adapted=score_rollout(generated,target,initial,statuses)
        native_metrics={k:native[k] for k in adapted}
        assert adapted==native_metrics
        issue={'task':task,'native':native_metrics,'adapter':adapted,'workbook_metric':grade_workbook(generated,target,initial)['cell_grade'],
               'recorded_execution_successes':statuses,'source_caveat':ops.get('source_caveat')}
        if tid in ['2183','2284']:
            direct=asdict(compute_reward(str(target),str(target),str(initial),mode='values_only'))
            issue['reference_vs_itself']=direct
            issue['adapter_reference_vs_itself']=grade_workbook(target,target,initial)['cell_grade']
            assert direct['total_reward']==0.8
        elif tid in ['1419','1322']:
            wb=openpyxl.load_workbook(target);pivot=next(p for ws in wb for p in ws._pivots)
            iw=openpyxl.load_workbook(initial);source=pivot.cache.cacheSource.worksheetSource
            ws=iw[source.sheet]
            issue['initial_source_dimensions']=ws.calculate_dimension()
            issue['target_cache_records']=pivot.cache.recordCount
            issue['target_cache_fields']=[f.name for f in pivot.cache.cacheFields]
            issue['target_row_fields']=[pivot.cache.cacheFields[f.x].name for f in pivot.rowFields if f.x>=0]
            issue['target_data_fields']=[f.name for f in pivot.dataFields]
            issue['prompt']=row['prompt'][-1]['content'].split('\n\nCurrent Sheet State',1)[0]
        else:
            iw=openpyxl.load_workbook(initial);tw=openpyxl.load_workbook(target)
            issue['missing_parameter']={'cell':'Sheet1!E21','input':iw['Sheet1']['E21'].value,'reference':tw['Sheet1']['E21'].value}
        report['issues'].append(issue)
        (output/'source-issues.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
        print(task,'native=',native_metrics['cell_grade'],'adapter=',adapted['cell_grade'],'score=',adapted['score'],flush=True)


if __name__=='__main__':main()
