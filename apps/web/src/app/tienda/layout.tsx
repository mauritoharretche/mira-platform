import type { Metadata } from 'next';
import Link from 'next/link';
import { CategoryNavigation, StorefrontHeader } from '@/features/storefront/components';
import { categories } from '@/features/storefront/server';
import './storefront.css';

export const metadata:Metadata={title:{default:'MIRA · Mercado Natural · Tienda ficticia',template:'%s · MIRA'},description:'Despensa y compra a granel en una tienda ficticia aislada. Sin venta, cobros ni entrega real.',robots:{index:false,follow:false}};
export default async function StorefrontLayout({children}:{children:React.ReactNode}){
 const values=await categories();
 return <div className="storefront"><a href="#shop-main" className="shop-skip">Ir al contenido de la tienda</a><div className="shop-demo">Tienda aislada · Datos y productos ficticios · Sin dinero ni entregas reales</div><div className="shop-container"><StorefrontHeader/><CategoryNavigation categories={values}/><main id="shop-main" tabIndex={-1}>{children}</main><footer className="shop-footer"><div><Link href="/tienda" className="shop-brand">MIRA<span>Mercado Natural</span></Link><p>Mirá lo bueno que es cuidarte.</p></div><p>Una experiencia de prueba para elegir con claridad.<br/>Información alimentaria no verificada se muestra como desconocida.<br/>No es un canal comercial habilitado.</p><Link href="/tienda/carrito">Revisar mi carrito</Link></footer></div></div>;
}
