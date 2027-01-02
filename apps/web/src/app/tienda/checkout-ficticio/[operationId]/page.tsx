import { notFound } from 'next/navigation';
import { uuid } from '@/lib/orders-api';
import { FictionalCheckout } from '@/features/storefront/provider-checkout';
export default async function Page({params}:{params:Promise<{operationId:string}>}){
 const {operationId}=await params;if(!uuid(operationId))notFound();
 return <FictionalCheckout key={operationId} operationId={operationId}/>;
}
