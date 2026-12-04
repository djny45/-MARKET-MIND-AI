export const dynamic="force-dynamic";
export async function POST(){return Response.json({signals:[],consensus:[],unavailable:true,reason:"Verified provider ingestion is not configured"},{status:503,headers:{"Cache-Control":"no-store"}});}
