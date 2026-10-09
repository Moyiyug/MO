import asyncio, json, sys, os
from pathlib import Path
from typing import Annotated
import operator
from importlib.metadata import version
os.environ['LITELLM_LOCAL_MODEL_COST_MAP']='True'
sys.path.insert(0,str(Path.cwd()/'apps/api'))
from langgraph.graph import StateGraph,START,END
from langgraph.types import Command
from langgraph.checkpoint.memory import InMemorySaver
from mo_api.workflows.state import MOState
from mo_api.workflows import execute_graph as production

class AppendState(MOState):
    evidence_items: Annotated[list[dict],operator.add]

async def run(mode):
    calls=[]
    async def repo(state):
        phase=len(state.get('ingested_repos',[]));calls.append({'node':'repo_ingest','phase':phase})
        update={'ingested_repos':['done'],'evidence_items':[{'id':'same-evidence'}]}
        if phase==0:return Command(update=update,goto='repo_ingest')
        return update
    async def code(state):
        calls.append({'node':'code_understanding','repo_calls':sum(c['node']=='repo_ingest' for c in calls)})
        return {'evidence_items':[{'id':'same-evidence'}],'code_insights':[]}
    async def noop(state):return {}
    production.repo_ingest=repo;production.code_understanding=code
    for name in ('paper_research','reproducibility','sandbox_runner','comparison_builder','report_writer'):setattr(production,name,noop)
    production.StateGraph=(lambda ignored:StateGraph(AppendState)) if mode=='append_reducer' else StateGraph
    saver=InMemorySaver()
    if mode=='exclusive_route':
        async def wrapped_repo(state):
            result=await repo(state)
            return result if isinstance(result,Command) else Command(update=result,goto='code_understanding')
        builder=StateGraph(MOState);builder.add_node('repo_ingest',wrapped_repo);builder.add_node('code_understanding',code)
        builder.add_edge(START,'repo_ingest');builder.add_edge('code_understanding',END)
        graph=builder.compile(checkpointer=saver)
    else:graph=production.build_execute_graph(saver)
    config={'configurable':{'thread_id':mode},'recursion_limit':10};result={'mode':mode}
    try:
        final=await graph.ainvoke({'evidence_items':[],'ingested_repos':[]},config)
        result.update(status='completed',evidence_count=len(final['evidence_items']),unique_evidence_count=len({x['id'] for x in final['evidence_items']}))
    except Exception as exc:result.update(status=type(exc).__name__,error=str(exc).splitlines()[0])
    try:await graph.aget_state(config);result['get_state']='ok'
    except Exception as exc:result['get_state']=type(exc).__name__
    result['calls']=calls
    return result
async def main():
    results={'langgraph':version('langgraph'),'runs':[await run(m) for m in ['current','append_reducer','exclusive_route']]}
    out=json.dumps(results,ensure_ascii=True,indent=2);print(out);Path(__file__).with_name('result.json').write_text(out,encoding='utf-8')
asyncio.run(main())
