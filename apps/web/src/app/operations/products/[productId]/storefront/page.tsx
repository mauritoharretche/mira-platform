import { notFound } from 'next/navigation';
import { OperationsShell } from '@/components/operations-shell';
import { PublicationEditor } from '@/features/storefront/publication';
import { uuid } from '@/lib/orders-api';
export default async function PublicationPage({params}:{params:Promise<{productId:string}>}){const {productId}=await params;if(!uuid(productId))notFound();return <OperationsShell><PublicationEditor key={productId} productId={productId}/></OperationsShell>;}
