export const dynamic="force-dynamic";
export async function GET(){return Response.json({signals:[],unavailable:true,reason:"No verified signal records are configured"},{status:503,headers:{"Cache-Control":"no-store"}});}
