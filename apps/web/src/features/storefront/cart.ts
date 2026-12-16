import { uuid } from '../../lib/orders-api';
import { quantityBase } from '../../lib/quantities';
import { isRecord, ShopError } from './api';
export const cartKey='mira-web01-cart-v1';
export type DraftLine={product_id:string;variant_id:string;quantity:string;unit:'EACH'|'G';price_revision_id:string;policy_version:string};
export function parseCart(raw:string|null):DraftLine[]|null{
 if(raw===null)return [];
 if(raw.length>8000)return null;
 try{const value=JSON.parse(raw);if(!isRecord(value)||Object.keys(value).sort().join()!=='lines,version'||value.version!==1||!Array.isArray(value.lines)||value.lines.length>10)return null;
  const lines=value.lines;
  if(!lines.every(l=>isRecord(l)&&Object.keys(l).sort().join()==='policy_version,price_revision_id,product_id,quantity,unit,variant_id'&&uuid(l.product_id)&&uuid(l.variant_id)&&uuid(l.price_revision_id)&&typeof l.policy_version==='string'&&/^[1-9][0-9]{0,18}$/.test(l.policy_version)&&BigInt(l.policy_version)<=9223372036854775807n&&typeof l.quantity==='string'&&l.quantity.length<=30&&['EACH','G'].includes(String(l.unit))&&quantityBase(l.quantity,l.unit as 'G')!==null&&quantityBase(l.quantity,l.unit as 'G')!>0n)||new Set(lines.map(l=>l.variant_id)).size!==lines.length)return null;
  return lines as DraftLine[];
 }catch{return null;}
}
export function readCart(){try{return localStorage.getItem(cartKey);}catch{return 'UNAVAILABLE';}}
export function saveCart(lines:DraftLine[]){const value=JSON.stringify({version:1,lines});if(parseCart(value)===null)throw new ShopError('invalid_cart');localStorage.setItem(cartKey,value);window.dispatchEvent(new Event(cartKey));}
export function addCart(line:DraftLine){const current=parseCart(readCart());if(current===null)throw new ShopError('invalid_cart');saveCart([...current.filter(l=>l.variant_id!==line.variant_id),line]);}
export function subscribeCart(callback:()=>void){const listener=(e:StorageEvent)=>{if(e.key===cartKey||e.key===null)callback();};window.addEventListener('storage',listener);window.addEventListener(cartKey,callback);return()=>{window.removeEventListener('storage',listener);window.removeEventListener(cartKey,callback);};}
