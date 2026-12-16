import { notFound } from 'next/navigation';
import { uuid } from '@/lib/orders-api';
import { CustomerOrderDetail } from '@/features/storefront/checkout';
export default async function OrderPage({params}:{params:Promise<{id:string}>}){const {id}=await params;if(!uuid(id))notFound();return <CustomerOrderDetail key={id} id={id}/>;}
