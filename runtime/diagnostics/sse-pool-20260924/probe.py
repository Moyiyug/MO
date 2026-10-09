import asyncio, json, os, sys, time
from pathlib import Path
os.environ['LITELLM_LOCAL_MODEL_COST_MAP'] = 'True'
sys.path.insert(0, str(Path.cwd()/'apps/api'))
from fastapi import FastAPI, Depends, HTTPException, Query, Request
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlmodel import Session, SQLModel, create_engine
from starlette.concurrency import run_in_threadpool
from sse_starlette.sse import EventSourceResponse
from mo_api.routers import events
from mo_api.storage.db import get_session
from mo_api.storage.repositories import TaskRepository
from mo_api.storage.tables import TaskTable
from mo_api.services.event_bus import EventBus
from importlib.metadata import version

BASE=Path(__file__).parent
class ProbeBus(EventBus):
    def list_since(self, task_id, since_seq): return []

class Connection:
    def __init__(self, app, path):
        self.queue=asyncio.Queue(); self.queue.put_nowait({'type':'http.request','body':b'','more_body':False})
        self.started=asyncio.Event(); self.status=None; self.error=None
        scope={'type':'http','asgi':{'version':'3.0','spec_version':'2.4'},'http_version':'1.1','method':'GET','scheme':'http','path':path,'raw_path':path.encode(),'query_string':b'','headers':[], 'server':('probe',80),'client':('probe',1000),'root_path':''}
        async def send(message):
            if message['type']=='http.response.start': self.status=message['status']; self.started.set()
        async def run():
            try: await app(scope,self.queue.get,send)
            except Exception as exc: self.error=type(exc).__name__; self.started.set()
        self.task=asyncio.create_task(run())
    async def close(self):
        self.queue.put_nowait({'type':'http.disconnect'})
        try: await asyncio.wait_for(self.task,1)
        except asyncio.TimeoutError: self.task.cancel(); await asyncio.gather(self.task,return_exceptions=True)

async def scenario(mode):
    engine=create_engine(f'sqlite:///{BASE/(mode+".db")}',connect_args={'check_same_thread':False},pool_size=2,max_overflow=0,pool_timeout=.15)
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        if session.get(TaskTable,'probe') is None:
            session.add(TaskTable(id='probe',goal='offline SSE lifecycle probe',status='EXECUTING'));session.commit()
    app=FastAPI(); bus=ProbeBus()
    def sessions():
        with Session(engine) as session: yield session
    app.dependency_overrides[get_session]=sessions
    app.dependency_overrides[events.get_bus]=lambda:bus
    if mode=='production': app.include_router(events.router)
    else:
        def require_task(task_id:str, session:Session=Depends(get_session,scope='function')):
            try:
                if TaskRepository(session).get(task_id) is None: raise HTTPException(404,'task not found')
            except PoolTimeout as exc: raise HTTPException(503,'event service temporarily unavailable') from exc
        @app.get('/api/tasks/{task_id}/events')
        async def short_stream(task_id:str,request:Request,since:int=Query(0,ge=0),checked:None=Depends(require_task)):
            async def gen():
                async for item in events._event_stream(task_id,since,bus):
                    if await request.is_disconnected(): break
                    yield item
            return EventSourceResponse(gen())
    conns=[]
    for _ in range(2 if mode=='production' else 20):
        c=Connection(app,'/api/tasks/probe/events');conns.append(c);await asyncio.wait_for(c.started.wait(),2);await asyncio.sleep(.005)
    result={'mode':mode,'streams':len(conns),'checked_out_while_idle':engine.pool.checkedout(),'statuses':[c.status for c in conns]}
    holds=[]
    if mode!='production': holds=[engine.connect(),engine.connect()]
    t=time.perf_counter()
    async def pulse():
        await asyncio.sleep(.02);return round((time.perf_counter()-t)*1000,1)
    pulse_task=asyncio.create_task(pulse())
    extra=Connection(app,'/api/tasks/probe/events');await asyncio.wait_for(extra.task,2)
    result.update(exhausted_status=extra.status,exhausted_error=extra.error,pulse_elapsed_ms=await pulse_task,checkout_wait_ms=round((time.perf_counter()-t)*1000,1))
    for h in holds:h.close()
    for c in conns:await c.close()
    result.update(checked_out_after_disconnect=engine.pool.checkedout(),subscribers_after_disconnect=sum(len(x) for x in bus._subscribers.values()))
    engine.dispose();return result

async def main():
    results={'versions':{n:version(n) for n in ['fastapi','sqlalchemy','sse-starlette']},'results':[await scenario('production'),await scenario('prototype')]}
    print(json.dumps(results,ensure_ascii=False,indent=2))
    (BASE/'result.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
asyncio.run(main())
