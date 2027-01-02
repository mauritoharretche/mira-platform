import { isRecord, money } from './api';
import { uuid } from '../../lib/orders-api';
import { validMeasurementTimestamp } from '../../lib/operations-api';
export const providerProfile = 'FICTIONAL_PROVIDER_CHECKOUT_V1' as const;
const version = (v:unknown):v is string => typeof v==='string'&&/^[1-9][0-9]{0,18}$/.test(v)&&BigInt(v)<=9223372036854775807n;
export type ProviderPending={format:1;profile:typeof providerProfile;owner:string;order:string;operation:string;version:string};
export type CheckoutReceipt={profile:typeof providerProfile;operation_id:string;owner_id:string;order_id:string;expected_version:string;accepted:true;checkout_path:string};
export type CheckoutProjection={profile:typeof providerProfile;owner_id:string;order_id:string;version:string;amount_ars:string;currency:'ARS';state:'READY'|'PENDING'|'UNCERTAIN'|'CREDITED'|'CLOSED_UNPAID'|'CANCELLED'|'CANCELED'|'EXPIRED'|'REQUIRES_REVIEW';order_state:string;reservation_expires_at:string;as_of:string;can_start:boolean};
export const providerPendingKey=(order:string)=>'mira-pay03d:'+order;
export function parseProviderPending(raw:string,owner:string,order:string):ProviderPending{
 if(raw.length>1000)throw new Error('Unverified checkout identity');
 const p=JSON.parse(raw);
 if(!isRecord(p)||Object.keys(p).sort().join()!=='format,operation,order,owner,profile,version'||p.format!==1||p.profile!==providerProfile||!uuid(p.owner)||!uuid(p.order)||!uuid(p.operation)||p.owner!==owner||p.order!==order||!version(p.version))throw new Error('Unverified checkout identity');
 return p as ProviderPending;
}
export function checkoutReceipt(value:unknown,p:ProviderPending):CheckoutReceipt{
 if(!isRecord(value)||Object.keys(value).sort().join()!=='accepted,checkout_path,expected_version,operation_id,order_id,owner_id,profile'||value.profile!==providerProfile||value.accepted!==true||value.owner_id!==p.owner||value.order_id!==p.order||value.operation_id!==p.operation||value.expected_version!==p.version||value.checkout_path!=='/tienda/checkout-ficticio/'+p.operation)throw new Error('Unverified checkout receipt');
 return value as CheckoutReceipt;
}
export function checkoutProjection(v:unknown,owner:string,order:string):CheckoutProjection{
 const keys='amount_ars,as_of,can_start,currency,order_id,order_state,owner_id,profile,reservation_expires_at,state,version';
 if(!isRecord(v)||Object.keys(v).sort().join()!==keys||v.profile!==providerProfile||!uuid(v.owner_id)||!uuid(v.order_id)||v.owner_id!==owner||v.order_id!==order||!version(v.version)||!money(v.amount_ars)||v.currency!=='ARS'||!['READY','PENDING','UNCERTAIN','CREDITED','CLOSED_UNPAID','CANCELLED','CANCELED','EXPIRED','REQUIRES_REVIEW'].includes(String(v.state))||!['RESERVED','PREPARING','READY','FULFILLED','CANCELLED','EXPIRED','INVALIDATED'].includes(String(v.order_state))||typeof v.can_start!=='boolean'||(v.can_start&&(v.state!=='READY'||v.order_state!=='RESERVED'))||!validMeasurementTimestamp(v.as_of)||!validMeasurementTimestamp(v.reservation_expires_at))throw new Error('Unverified checkout projection');
 return {...v} as CheckoutProjection;
}
export const checkoutLabels:Record<CheckoutProjection['state'],string>={READY:'Listo para iniciar el checkout ficticio',PENDING:'Pago ficticio pendiente de verificación',UNCERTAIN:'Estamos verificando tu pago. No hace falta volver a pagar.',CREDITED:'Pago ficticio acreditado. No autoriza la entrega.',CLOSED_UNPAID:'Intento cerrado sin pago verificado. No se habilita otro envío.',CANCELLED:'Pedido cancelado',CANCELED:'Pedido cancelado',EXPIRED:'Reserva vencida',REQUIRES_REVIEW:'El pago requiere revisión autorizada. No vuelvas a pagar.'};
