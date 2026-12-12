export const dynamic="force-dynamic";
export async function GET(){return Response.json({error:"agent_data_unavailable",reason:"No verified agent records are configured"},{status:503,headers:{"Cache-Control":"no-store"}});}
