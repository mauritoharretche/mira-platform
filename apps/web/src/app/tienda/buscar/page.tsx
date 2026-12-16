import Link from 'next/link';
import { catalog, categories } from '@/features/storefront/server';
import { EmptyState, ErrorState, FilterPanel, ProductCard, SearchInput } from '@/features/storefront/components';
import { ProductSelection } from '@/features/storefront/selection';
export default async function Browse({searchParams}:{searchParams:Promise<Record<string,string|string[]|undefined>>}){
 const input=await searchParams;const allowed=['query','category','unit','sort','after'];
 if(Object.keys(input).some(k=>!allowed.includes(k)||Array.isArray(input[k]))||(input.query?.length??0)>90)return <ErrorState>Usá una búsqueda de hasta tres palabras y los filtros disponibles.</ErrorState>;
 const values=Object.fromEntries(Object.entries(input).filter(([,v])=>typeof v==='string')) as Record<string,string>;
 const [page,groups]=await Promise.all([catalog(values),categories()]);
 return <><header className="shop-page-heading"><p className="shop-eyebrow">Para armar tu despensa</p><h1>{values.query?'Buscamos: '+values.query:'Explorar la despensa'}</h1><p>Sólo productos publicados y compatibles. La disponibilidad se verifica para la cantidad elegida.</p></header><SearchInput query={values.query}/><FilterPanel categories={groups} values={values}/>{page.items.length?<div className="shop-product-grid">{page.items.map(p=><ProductCard key={p.id} product={p} action={p.variants.length===1&&p.variants[0].unit==='EACH'?<ProductSelection key={[p.id,p.version,...p.variants.map(v=>v.price_revision_id)].join(':')} product={p} compact/>:undefined}/>)}</div>:<EmptyState title="No encontramos productos con esos filtros"><p>Probá menos palabras, otra categoría o términos como avena y semillas cuando estén publicados. No reemplazamos automáticamente tu búsqueda.</p><Link className="shop-button-secondary" href="/tienda/buscar">Quitar filtros y explorar</Link></EmptyState>}{page.next_cursor&&<Link className="shop-button-secondary" href={'/tienda/buscar?'+new URLSearchParams({...values,after:page.next_cursor})}>Ver la siguiente página</Link>}</>;
}
