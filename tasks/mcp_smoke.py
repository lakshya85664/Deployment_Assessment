import asyncio
import json
import sys
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
from tasks.verify_local import report

def payload(result):
    assert not result.isError
    data=getattr(result,"structuredContent",None)
    if isinstance(data,dict):return data
    return json.loads(next(c.text for c in result.content if hasattr(c,"text")))

async def main():
    params=StdioServerParameters(command=sys.executable,args=["-m","src.mcp_server"])
    async with stdio_client(params) as (r,w):
        async with ClientSession(r,w) as session:
            await session.initialize()
            names=[t.name for t in (await session.list_tools()).tools]
            assert {"invoke_chain","readiness"}<=set(names)
            invoke=payload(await session.call_tool("invoke_chain",{"question":"Deployment"}))
            ready=payload(await session.call_tool("readiness",{}))
            assert invoke["answer"] and ready["ready"] is True
            report("mcp_smoke",{"tools":names,"invoke_success":True,"readiness_success":True,"request_id":invoke["request_id"]})

if __name__=="__main__":asyncio.run(asyncio.wait_for(main(),timeout=60))
