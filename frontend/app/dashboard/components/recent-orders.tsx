import { StatusBadge } from '@/components/admin/status-badge';
import { Card } from '@/components/ui/card';
import {
Table,
TableBody,
TableCell,
TableHead,
TableHeader,
TableRow,
} from '@/components/ui/table';
import { RecentOrderSummary } from '@/lib/types';
import { displayDate,formatCurrency } from '@/lib/utils';

interface RecentOrdersProps {
  orders: RecentOrderSummary[];
}

export function RecentOrders({ orders }: RecentOrdersProps) {
  return (
    <Card>
      <div className="p-6 border-b border-border">
        <h2 className="text-lg font-semibold text-foreground">Recent Orders</h2>
      </div>
      <div className="overflow-x-auto">
        <Table>
          <TableHeader>
            <TableRow className="border-border bg-background">
              <TableHead className="text-muted-foreground">Product</TableHead>
              <TableHead className="text-muted-foreground">Qty</TableHead>
              <TableHead className="text-muted-foreground">Total</TableHead>
              <TableHead className="text-muted-foreground">Status</TableHead>
              <TableHead className="text-muted-foreground">Payment</TableHead>
              <TableHead className="text-right text-muted-foreground">Date</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {orders.length === 0 && <TableRow><TableCell colSpan={6} className="py-10 text-center text-sm text-muted-foreground">No recent orders.</TableCell></TableRow>}
            {orders.map((order) => (
              <TableRow key={order.id} className="border-border">
                <TableCell className="font-medium text-foreground">
                  {order.product_name}
                </TableCell>
                <TableCell className="text-muted-foreground">{order.quantity}</TableCell>
                <TableCell className="font-medium text-foreground">
                  {formatCurrency(order.total, order.currency)}
                </TableCell>
                <TableCell>
                  <StatusBadge status={order.status} />
                </TableCell>
                <TableCell>
                  <StatusBadge status={order.payment_status} />
                </TableCell>
                <TableCell className="text-right text-muted-foreground text-sm">
                  {displayDate(order.created_at, 'MMM dd')}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </Card>
  );
}
