export const dynamic="force-dynamic";
export async function GET(){return Response.json({items:[],total:0,page:1,perPage:12,totalPages:0,unavailable:true,reason:"No verified agent records are configured"},{status:503,headers:{"Cache-Control":"no-store"}});}
