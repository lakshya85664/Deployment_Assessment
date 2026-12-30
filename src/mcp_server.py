"""MCP v1 stdio endpoint, using the same bounded LangChain service."""
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP
from src.config import Settings
from src.service import Service,Failure,ROOT

load_dotenv(ROOT/".env")
service=Service(Settings.from_env())
mcp=FastMCP("Deployment Lab")
@mcp.tool()
async def invoke_chain(question:str)->dict:
    """Invoke the deployed chain with the same validation and limits."""
    trace=service.trace()
    try:return await service.invoke(question,trace)
    except Failure as exc:return {"error":{"code":exc.code},"request_id":trace.rid}
@mcp.tool()
async def readiness()->dict:
    """Check the deployment dependencies."""
    ok,reason=await service.ready()
    return {"ready":ok,"reason":reason,"version":service.settings.version}
if __name__=="__main__":
    mcp.run(transport="stdio")
