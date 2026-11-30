import {describe,expect,it} from "vitest";
import {validCashSession,validSettlement,validFinancialResult,validClosing,validReturn,validReturnPreview,exactMoney,baseQuantity,parsePendingFinancial,nextCashSession,CashSession,Settlement,FinancialResult,Closing,ReturnReceipt,ReturnPreview} from "./cash-api";
import {Sale} from "./pos-api";
const id=(n:number)=>`00000000-0000-4000-8000-${String(n).padStart(12,"0")}`;
const timestamp="2026-11-30T15:00:00Z";
const session=():CashSession=>({id:id(1),register_id:id(2),register_code:"FIC-TILL",register_name:"Fictional register",responsible_actor_id:"1",state:"OPEN",version:"2",opening_ars:"1000.00",opened_at:timestamp,opened_by:"1",closed_at:null,closed_by:null});
const settlement=():Settlement=>({id:id(3),sale_id:id(4),session_id:id(1),amount_ars:"100.00",currency:"ARS",provenance:"LOCAL_SIMULATED",created_at:timestamp,tenders:[{id:id(5),kind:"CASH",applied_ars:"100.00",received_ars:"150.00",change_ars:"50.00",provenance:"LOCAL_SIMULATED"}]});
const sale=():Sale=>({id:id(4),operation_id:id(6),quote_id:id(7),state:"COMMITTED_LOCALLY_SETTLED",settlement:"LOCAL_SIMULATED",total_ars:"100.00",currency:"ARS",actor_id:"1",created_at:timestamp,reservation_id:id(8),notice:"Fictional internal record",lines:[{variant_id:id(9),product_name:"Fictional product",variant_label:"Fictional pack",sku:"FIC-CASH",barcode:null,sale_unit:"EACH",accounting_unit:"EACH",price_amount:"100.00",price_basis:"PER_VARIANT",available_quantity:"9",eligible:true,unavailable_reasons:[],quantity:"1",unit:"EACH",measurement:null,amount_ars:"100.00",price_revision_id:id(10),measurement_version:"1",rounding:"HALF_EVEN_CENTS_PER_LINE",line_id:id(11)}],inventory_trace:{state:"CONSUMED",allocations:[{lot_code:"FIC",location_code:"FIC",quantity:"1",unit:"EACH",stock_movement_id:id(12)}]}});
const outcome=():FinancialResult=>({operation_id:id(6),action:"sale.settled",session:session(),settlement:settlement(),sale:sale()});
const closing=():Closing=>({opening_ars:"1000.00",expected_ars:"1100.00",counted_ars:"1099.00",variance_ars:"-1.00",ledger_by_kind:{OPENING:"1000.00",CASH_SALE:"100.00"},sales_count:1,sales_ars:"100.00",returns_count:0,returns_ars:"0.00",tender_sales:{CASH:"100.00"},tender_refunds:{},currency:"ARS",provenance:"LOCAL_SIMULATED"});
const returned=():ReturnReceipt=>({id:id(20),sale_id:id(4),session_id:id(1),operation_id:id(21),amount_ars:"100.00",actor_id:"1",reason:"Fictional return",created_at:timestamp,provenance:"LOCAL_SIMULATED",lines:[{original_line_id:id(11),quantity_base:"1",unit:"EACH",amount_ars:"100.00",disposition:"NONE",stock_trace:[]}],refunds:[{tender_id:id(5),amount_ars:"100.00",kind:"CASH",provenance:"LOCAL_SIMULATED"}]});

describe("POS-02 exact financial DTOs",()=>{
 it("accepts exact bounded ARS cents and rejects coercion/rounding",()=>{for(const value of [true,1,1.1,"1e2","NaN","-1.00","1.001","1000000000000.00"])expect(exactMoney(value)).toBe(false);expect(exactMoney("0.00")).toBe(true);expect(exactMoney("999999999999.99")).toBe(true);});
 it("validates session lifecycle and actual timestamp before render",()=>{expect(validCashSession(session())).toBe(true);expect(validCashSession({...session(),opened_at:"2026-02-30T00:00:00Z"})).toBe(false);expect(validCashSession({...session(),state:"CLOSED"})).toBe(false);});
 it("cash received includes change, applied alone is settlement",()=>{expect(validSettlement(settlement())).toBe(true);const r=settlement();r.tenders[0].change_ars="49.99";expect(validSettlement(r)).toBe(false);});
 it("non-cash provenance cannot claim real payment or change",()=>{const r=settlement();r.tenders[0].kind="CARD";expect(validSettlement(r)).toBe(false);r.tenders[0].change_ars="0.00";r.tenders[0].received_ars="100.00";expect(validSettlement(r)).toBe(true);expect(validSettlement({...r,provenance:"PROVIDER_CONFIRMED" as never})).toBe(false);});
 it("requires exact total and unique tender identity and kind",()=>{const r=settlement();r.amount_ars="100.01";expect(validSettlement(r)).toBe(false);r.amount_ars="200.00";r.tenders.push({...r.tenders[0]});expect(validSettlement(r)).toBe(false);});
 it("binds committed outcome to exact operation and action",()=>{expect(validFinancialResult(outcome(),id(6),"sale.settled")).toBe(true);expect(validFinancialResult(outcome(),id(99),"sale.settled")).toBe(false);expect(validFinancialResult(outcome(),id(6),"session.opened")).toBe(false);});
 it("rejects inconsistent sale/settlement identity or malformed write DTO",()=>{const r=outcome();r.settlement!.sale_id=id(99);expect(validFinancialResult(r)).toBe(false);const s=outcome();s.sale!.created_at="invalid";expect(validFinancialResult(s)).toBe(false);});
 it("preserves pending identity across reload without storing credentials",()=>{const p={operationId:id(6),action:"sale.settled",quoteId:id(7)};expect(parsePendingFinancial(JSON.stringify(p))).toEqual(p);expect(parsePendingFinancial("STORAGE_UNAVAILABLE")).toBeNull();expect(parsePendingFinancial('{broken')).toBeNull();expect(parsePendingFinancial(JSON.stringify({...p,action:"retry"}))).toBeNull();});
 it("reconciliation variance is counted minus expected, never an adjustment",()=>{expect(validClosing(closing())).toBe(true);expect(validClosing({...closing(),variance_ars:"1.00"})).toBe(false);expect(validClosing({...closing(),ledger_by_kind:{INVENTED:"1.00"}})).toBe(false);});
 it("return exact refund allocations equal original-derived rounded amount",()=>{expect(validReturn(returned())).toBe(true);const r=returned();r.refunds[0].amount_ars="99.99";expect(validReturn(r)).toBe(false);});
 it("physical return needs blocked/quarantine allocation trace",()=>{const r=returned();r.lines[0].disposition="PENDING_INSPECTION";expect(validReturn(r)).toBe(false);r.lines[0].stock_trace=[{original_allocation_id:id(30),original_lot_id:id(31),returned_lot_id:id(32),location_id:id(33),quantity_base:"1",unit:"EACH",status:"QUARANTINE",stock_movement_id:id(34)}];expect(validReturn(r)).toBe(true);r.lines[0].stock_trace[0].status="ACTIVE" as never;expect(validReturn(r)).toBe(false);});
 it("read-only return preview requires exact source and state digest",()=>{const p:ReturnPreview={sale_id:id(4),amount_ars:"100.00",expected_return_state:"a".repeat(64),currency:"ARS",provenance:"LOCAL_SIMULATED",lines:[{line_id:id(11),amount_ars:"100.00",quantity_base:"1",unit:"EACH",disposition:"NONE",location_id:null}],tenders:[{tender_id:id(5),kind:"CASH",remaining_ars:"100.00"}]};expect(validReturnPreview(p,id(4))).toBe(true);expect(validReturnPreview(p,id(99))).toBe(false);expect(validReturnPreview({...p,expected_return_state:"invalid"},id(4))).toBe(false);});
 it("renders measured base quantities exactly without binary floats",()=>{expect(baseQuantity("1234567890123456789","G")).toBe("1234567890123456.789");expect(baseQuantity("1","G")).toBe("0.001");expect(baseQuantity("10","EACH")).toBe("10");});
 it("recovered old receipts preserve newer session state and selected drawer",()=>{
  const current={...session(),state:"COUNTED" as const,version:"8"};
  expect(nextCashSession(current,session(),"sale.settled",true)).toBe(current);
  const other={...session(),id:id(90)};
  expect(nextCashSession(other,session(),"sale.settled",true)).toBe(other);
  expect(nextCashSession(other,session(),"session.opened",false).id).toBe(session().id);
  expect(nextCashSession(null,session(),"session.opened",true).id).toBe(session().id);
 });
 it("no response reopens a counted/closed session or regresses a version",()=>{
  const current={...session(),state:"CLOSED" as const,version:"10",closed_at:timestamp,closed_by:"1"};
  expect(nextCashSession(current,{...session(),version:"11"},"sale.settled",false)).toBe(current);
  expect(nextCashSession(session(),{...session(),version:"1"},"sale.settled",false).version).toBe("2");
 });

});
