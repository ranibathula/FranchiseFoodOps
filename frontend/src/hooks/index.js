import { useEffect, useRef, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { useData } from '../context/DataContext';
import { useOperationsPreview } from '../context/OperationsPreviewContext';
import { buildOperationalAlerts } from '../data/alerts';

export function useFakeLoad(ms = 600) {
  const [loading, setLoading] = useState(true);
  useEffect(() => { const t = setTimeout(() => setLoading(false), ms); return () => clearTimeout(t); }, [ms]);
  return loading;
}
export function usePagination(list, size = 8) {
  const [page, setPage] = useState(1);
  const pages = Math.max(1, Math.ceil(list.length / size));
  const current = Math.min(page, pages);
  return { page: current, setPage, pages, total: list.length, size, slice: list.slice((current - 1) * size, current * size) };
}
export function useOutside(onClose) {
  const ref = useRef(null);
  useEffect(() => {
    const h = (e) => ref.current && !ref.current.contains(e.target) && onClose();
    document.addEventListener('mousedown', h);
    return () => document.removeEventListener('mousedown', h);
  }, [onClose]);
  return ref;
}
// Branches visible to the current demo role.
export function useScope() {
  const { role } = useAuth();
  const { branches, hasLiveData } = useData();
  // With a live backend the API has already limited branches to this user's outlets (owners can be assigned any set).
  const scopeBranches = hasLiveData || role.scope === 'all' ? branches : branches.filter((b) => role.scope.includes(b.id));
  return { scopeBranches, ids: scopeBranches.map((b) => b.id) };
}

export function useOperationalAlerts() {
  const { role, roleKey } = useAuth();
  const { branches, orders, inventory, hasLiveData } = useData();
  const { scopeBranches, ids } = useScope();
  const { attendanceRecords, dismissedAlerts, readAlertIds, dismissAlert, markAlertRead, markAlertsRead } = useOperationsPreview();
  const date = new Date();
  const dateKey = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
  const generated = buildOperationalAlerts({
    branches: scopeBranches,
    orders: orders.filter((order) => ids.includes(order.branchId)),
    attendance: attendanceRecords.filter((record) => record.date === dateKey && ids.includes(record.branchId)),
    inventory: role.canManageInventory ? inventory.filter((item) => ids.includes(item.branchId)) : [],
    date,
    hasLiveData,
    includeBusinessAlerts: roleKey !== 'staff',
    includeInventoryAlerts: role.canManageInventory
  });
  const routeKeys = { '/inventory': 'inventory', '/attendance': 'attendance', '/orders': 'orders', '/branches': 'branches', '/analytics': 'analytics' };
  const alerts = generated.filter((alert) => !dismissedAlerts.includes(alert.id))
    .map((alert) => ({
      ...alert,
      to: alert.to && role.nav.includes(routeKeys[alert.to]) ? alert.to : null,
      unread: !readAlertIds.includes(alert.id)
    }));
  return {
    alerts,
    unreadCount: alerts.filter((alert) => alert.unread).length,
    dismissAlert,
    markAlertRead,
    markAllRead: () => markAlertsRead(alerts.map((alert) => alert.id))
  };
}
