package dev.nexus.commerce;

import java.util.Map;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.web.bind.annotation.*;

/** Fixed read-only URLs for the pinned Harness HTTP adapter. */
@RestController
@RequestMapping("/api/v1/tools")
@ConditionalOnProperty(name="nexus.mode",havingValue="commerce",matchIfMissing=true)
class ToolApi {
    private static final Logger LOG=LoggerFactory.getLogger(ToolApi.class);
    private final Commerce commerce;
    private final Identity identity;
    ToolApi(Commerce commerce,Identity identity) { this.commerce=commerce; this.identity=identity; }

    @GetMapping("/{tool}")
    Object call(@RequestHeader(value="Authorization",required=false) String bearer,@PathVariable String tool,
        @RequestParam(name="order_id",required=false) String order,
        @RequestParam(name="return_id",required=false) String returned,
        @RequestParam(name="receipt_id",required=false) String receipt,
        @RequestParam(name="approval_id",required=false) String approval,
        @RequestParam(name="sku",defaultValue="headphones") String sku,
        @RequestParam(name="quantity",required=false) Integer quantity,
        @RequestHeader(value="X-Nexus-Run-Id",required=false) String run,
        @RequestHeader(value="X-Nexus-Trace-Id",required=false) String trace) {
        var a=identity.require(bearer);
        Identity.requireRole(a,Identity.Role.SERVICE_ACCOUNT);
        if(run!=null && trace!=null && run.matches("[A-Za-z0-9_.:-]{1,128}")
                && trace.matches("[a-f0-9]{32}") && tool.matches("[a-z_]{1,50}"))
            LOG.info("commerce_tool={} run={} trace={}",tool,run,trace);
        return switch(tool) {
            case "query_order" -> commerce.order(a,required(order));
            case "list_customer_orders" -> Map.of("orders",commerce.orders(a));
            case "query_order_items" -> Map.of("items",commerce.items(a,required(order)));
            case "query_return_request" -> returned==null
                ? Map.of("returns",commerce.returns(a,required(order))) : commerce.returned(a,returned);
            case "query_warehouse_receipt" -> receipt==null
                ? byOrder(a,required(order),sku) : commerce.receipt(a,receipt);
            case "get_return_policy" -> commerce.policy(a,required(order),sku);
            case "calculate_refund" -> commerce.quote(a,new Api.QuoteForm(required(order),sku,null,returned,quantity));
            case "query_refund_history" -> commerce.history(a,required(order)).getFirst();
            case "query_approval_status" -> commerce.approval(a,required(approval));
            default -> throw ApiError.missing("UNKNOWN_TOOL");
        };
    }
    private Object byOrder(Identity.Actor a,String order,String sku) {
        Object id=commerce.items(a,order).stream().filter(item->sku.equals(item.get("product_id")))
            .findFirst().orElseThrow(()->ApiError.missing("ITEM_NOT_FOUND")).get("id");
        return commerce.returns(a,order).stream().filter(r->id.equals(r.get("item_id")))
            .findFirst().filter(r->r.get("warehouse_receipt_id")!=null)
            .map(r->commerce.receipt(a,r.get("warehouse_receipt_id").toString()))
            .orElseThrow(()->ApiError.missing("RECEIPT_NOT_FOUND"));
    }
    private static String required(String value) {
        if(value==null || value.isBlank() || value.length()>80) throw new ApiError(400,"INVALID_REQUEST");
        return value;
    }
}
