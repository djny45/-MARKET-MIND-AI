import {isDatabaseConfigured,withDatabaseTimeout} from "@/db";
import {getAgentDetail} from "@/lib/engine";
export const dynamic="force-dynamic";
export async function GET(_request:Request,context:{params:Promise<{id:string}>}){
 const {id}=await context.params;const agentId=Number(id);
 if(!Number.isInteger(agentId)||agentId<1)return Response.json({error:"invalid_agent_id"},{status:400});
 if(!isDatabaseConfigured())return Response.json({error:"agent_data_unavailable"},{status:503});
 try{const result=await withDatabaseTimeout(getAgentDetail(agentId));if(!result)return Response.json({error:"not_found"},{status:404});return Response.json({...result,unavailable:false},{headers:{"Cache-Control":"no-store"}});}catch{return Response.json({error:"agent_data_unavailable"},{status:503});}
}
