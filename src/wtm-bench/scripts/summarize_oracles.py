"""Verify every expected task result, execution trace, and final task checksum."""
import argparse
import json
from pathlib import Path
from harbor.models.task.task import Task


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--tasks-dir',type=Path,required=True)
    p.add_argument('--jobs-dir',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    manifest=json.loads((args.tasks_dir/'generation-manifest.json').read_text())
    expected={x['name']:x for x in manifest['tasks']}
    if len(expected) != len(manifest['tasks']):
        raise ValueError('Duplicate expected task names')
    if not args.jobs_dir.is_dir():
        raise FileNotFoundError(args.jobs_dir)
    results={}
    for path in args.jobs_dir.glob('*/result.json'):
        result=json.loads(path.read_text())
        name=result.get('task_name')
        if name not in expected:raise ValueError('Unexpected task result: '+str(name))
        if name in results:raise ValueError('Duplicate task result: '+name)
        task=Task(args.tasks_dir/expected[name]['directory'])
        trace=path.parent/'artifacts/output/tool-history.json'
        history=json.loads(trace.read_text()) if trace.is_file() else []
        reward=(result.get('verifier_result') or {}).get('rewards',{}).get('reward')
        record={'upstream_id':expected[name]['upstream_id'],'task':name,'reward':reward,
                'exception':result.get('exception_info'),
                'tool_successes':[x['success'] for x in history],
                'task_checksum':result.get('task_checksum'),
                'matches_final_task':task.checksum==result.get('task_checksum')}
        record['accepted']=(reward==1.0 and not record['exception'] and bool(history)
                            and all(record['tool_successes']) and record['matches_final_task'])
        results[name]=record
    missing=sorted(set(expected)-set(results))
    report={'expected':len(expected),'completed':len(results),'missing':missing,
            'accepted':sum(x['accepted'] for x in results.values()),
            'results':[results[k] for k in sorted(results)]}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
    print(f"Expected {len(expected)}; distinct completed {len(results)}; accepted {report['accepted']}; missing {len(missing)}")
    for r in report['results']:
        if not r['accepted']:
            print(r['upstream_id'], 'reward=',r['reward'],'exception=',bool(r['exception']),
                  'all_tools_successful=',bool(r['tool_successes']) and all(r['tool_successes']),
                  'matches_final_task=',r['matches_final_task'])
    if len(expected)!=150 or missing or report['accepted']!=150:
        raise SystemExit(1)
    print('PASS: 150/150 distinct expected tasks each have reward 1.0, clean execution, and matching final checksums.')


if __name__=='__main__':main()
