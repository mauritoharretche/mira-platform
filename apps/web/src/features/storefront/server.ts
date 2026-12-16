import { cache } from 'react';
import { connection } from 'next/server';
import { notFound } from 'next/navigation';
import { CatalogPage, Category, isRecord, Product, validProduct } from './api';

export async function publicRead(path:string):Promise<unknown>{
 await connection(); // Native request only: no fictional commerce fetch while building.
 if(process.env.MIRA_STOREFRONT_BUILD_DISABLED==='1'||process.env.MIRA_DEPLOYMENT_BUILD==='1'||process.env.MIRA_RUNTIME_PROFILE)notFound();
 const origin=new URL(process.env.MIRA_API_BASE_URL??'http://127.0.0.1:8000');
 if(!['http:','https:'].includes(origin.protocol)||!['localhost','127.0.0.1','[::1]'].includes(origin.hostname)||origin.username||origin.password||origin.pathname!=='/'||origin.search||origin.hash)throw new Error('Loopback storefront API required');
 const response=await fetch(origin.origin+'/api/v1/storefront'+path,{cache:'no-store',signal:AbortSignal.timeout(10000)});
 if(!response.ok){if(response.status===404)notFound();throw new Error('Isolated storefront unavailable');}
 const raw=await response.text();if(raw.length>1000000)throw new Error('Bounded storefront response required');return JSON.parse(raw);
}
export const categories=cache(async ():Promise<Category[]>=>{const r=await publicRead('/categories');if(!isRecord(r)||!Array.isArray(r.items)||r.items.length>200||!r.items.every(c=>isRecord(c)&&typeof c.id==='string'&&c.slug==='categoria-'+c.id&&typeof c.name==='string'))throw new Error('Invalid category response');return r.items as Category[];});
export async function catalog(filters:Record<string,string>):Promise<CatalogPage>{const r=await publicRead('/catalog?'+new URLSearchParams(filters));if(!isRecord(r)||!Array.isArray(r.items)||!r.items.every(validProduct)||!(r.next_cursor===null||typeof r.next_cursor==='string'))throw new Error('Invalid public catalog response');return r as CatalogPage;}
export async function product(slug:string):Promise<Product>{const r=await publicRead('/products/'+encodeURIComponent(slug));if(!validProduct(r))throw new Error('Invalid public product response');return r;}
