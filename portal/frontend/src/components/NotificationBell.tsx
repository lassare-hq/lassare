'use client';

/**
 * Notification Bell Component
 *
 * Displays notification bell with unread count badge.
 * Clicking opens a popover with notification list.
 * Supports mark as read and mark all as read.
 */

import React, { useState, useEffect, useCallback } from 'react';
import {
  Badge,
  Popover,
  List,
  Button,
  Typography,
  Space,
  Empty,
  Spin,
  Tag,
  Tooltip,
  Divider,
} from 'antd';
import {
  BellOutlined,
  CheckOutlined,
  CheckCircleOutlined,
  CloseCircleOutlined,
  ClockCircleOutlined,
  WarningOutlined,
  TeamOutlined,
  SafetyOutlined,
  ApiOutlined,
  InfoCircleOutlined,
} from '@ant-design/icons';
import api from '@/services/api-client';
import { useAuth } from '@/contexts/AuthContext';
import dayjs from 'dayjs';
import relativeTime from 'dayjs/plugin/relativeTime';
import { useRouter } from 'next/navigation';

dayjs.extend(relativeTime);

const { Text, Paragraph } = Typography;

interface Notification {
  notificationId: string;
  type: string;
  title: string;
  message: string;
  priority: string;
  actionUrl: string | null;
  actionLabel: string | null;
  isRead: boolean;
  createdAt: string;
}

// Map notification types to icons
const getNotificationIcon = (type: string) => {
  const icons: Record<string, React.ReactNode> = {
    approval_request: <ClockCircleOutlined style={{ color: '#1890ff' }} />,
    approval_granted: <CheckCircleOutlined style={{ color: '#52c41a' }} />,
    approval_denied: <CloseCircleOutlined style={{ color: '#ff4d4f' }} />,
    approval_timeout: <ClockCircleOutlined style={{ color: '#faad14' }} />,
    webhook_failure: <ApiOutlined style={{ color: '#ff4d4f' }} />,
    circuit_breaker: <WarningOutlined style={{ color: '#ff4d4f' }} />,
    team_invitation: <TeamOutlined style={{ color: '#1890ff' }} />,
    team_member_joined: <TeamOutlined style={{ color: '#52c41a' }} />,
    team_member_removed: <TeamOutlined style={{ color: '#ff4d4f' }} />,
    security_alert: <SafetyOutlined style={{ color: '#ff4d4f' }} />,
    new_login: <SafetyOutlined style={{ color: '#faad14' }} />,
    usage_warning: <WarningOutlined style={{ color: '#faad14' }} />,
    system: <InfoCircleOutlined style={{ color: '#1890ff' }} />,
  };
  return icons[type] || <BellOutlined style={{ color: '#1890ff' }} />;
};

// Map priority to tag color
const getPriorityColor = (priority: string) => {
  const colors: Record<string, string> = {
    urgent: 'red',
    high: 'orange',
    medium: 'blue',
    low: 'default',
  };
  return colors[priority] || 'default';
};

export default function NotificationBell(): React.JSX.Element {
  const router = useRouter();
  const { isAuthenticated } = useAuth();
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [notifications, setNotifications] = useState<Notification[]>([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const [markingRead, setMarkingRead] = useState<string | null>(null);

  const fetchNotifications = useCallback(async () => {
    // Don't fetch if not authenticated
    if (!isAuthenticated) return;
    setLoading(true);
    try {
      const response = await api.get<{
        notifications: Notification[];
        total: number;
        unreadCount: number;
      }>('/notifications', { params: { includeRead: true, limit: 20 } });

      setNotifications(response.data.notifications);
      setUnreadCount(response.data.unreadCount);
    } catch (error) {
      console.error('Failed to fetch notifications:', error);
      // Don't show error - silently fail for non-critical feature
    } finally {
      setLoading(false);
    }
  }, [isAuthenticated]);

  // Fetch notifications on mount and when popover opens
  useEffect(() => {
    if (open && isAuthenticated) {
      fetchNotifications();
    }
  }, [open, isAuthenticated, fetchNotifications]);

  // Removed 60-second polling - notifications are fetched only when popover opens
  // This eliminates ~43k API Gateway requests/month per open browser tab
  // Future: could add browser push notifications for real-time updates

  const handleMarkAsRead = async (notificationId: string) => {
    setMarkingRead(notificationId);
    try {
      await api.patch(`/notifications/${notificationId}/read`);
      setNotifications((prev) =>
        prev.map((n) => (n.notificationId === notificationId ? { ...n, isRead: true } : n))
      );
      setUnreadCount((prev) => Math.max(0, prev - 1));
    } catch (error) {
      console.error('Failed to mark notification as read:', error);
    } finally {
      setMarkingRead(null);
    }
  };

  const handleMarkAllAsRead = async () => {
    setMarkingRead('all');
    try {
      await api.patch('/notifications/read-all');
      setNotifications((prev) => prev.map((n) => ({ ...n, isRead: true })));
      setUnreadCount(0);
    } catch (error) {
      console.error('Failed to mark all notifications as read:', error);
    } finally {
      setMarkingRead(null);
    }
  };

  const handleNotificationClick = (notification: Notification) => {
    // Mark as read
    if (!notification.isRead) {
      handleMarkAsRead(notification.notificationId);
    }

    // Navigate if action URL provided
    if (notification.actionUrl) {
      setOpen(false);
      router.push(notification.actionUrl);
    }
  };

  const content = (
    <div style={{ width: 360, maxHeight: 480, overflow: 'hidden' }}>
      {/* Header */}
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          padding: '8px 0',
          borderBottom: '1px solid #f0f0f0',
        }}
      >
        <Text strong>Notifications</Text>
        {unreadCount > 0 && (
          <Button
            type="link"
            size="small"
            icon={<CheckOutlined />}
            loading={markingRead === 'all'}
            onClick={handleMarkAllAsRead}
          >
            Mark all read
          </Button>
        )}
      </div>

      {/* Content */}
      <div style={{ maxHeight: 400, overflowY: 'auto' }}>
        {loading ? (
          <div style={{ textAlign: 'center', padding: '40px' }}>
            <Spin />
          </div>
        ) : notifications.length === 0 ? (
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description="No notifications"
            style={{ padding: '40px 0' }}
          />
        ) : (
          <List
            dataSource={notifications}
            renderItem={(notification) => (
              <List.Item
                style={{
                  padding: '12px 8px',
                  cursor: notification.actionUrl ? 'pointer' : 'default',
                  backgroundColor: notification.isRead ? 'transparent' : '#f6ffed',
                  borderBottom: '1px solid #f0f0f0',
                }}
                onClick={() => handleNotificationClick(notification)}
              >
                <List.Item.Meta
                  avatar={
                    <div style={{ fontSize: 20, marginTop: 4 }}>
                      {getNotificationIcon(notification.type)}
                    </div>
                  }
                  title={
                    <Space>
                      <Text strong={!notification.isRead}>{notification.title}</Text>
                      {notification.priority === 'urgent' || notification.priority === 'high' ? (
                        <Tag color={getPriorityColor(notification.priority)} style={{ fontSize: 10 }}>
                          {notification.priority}
                        </Tag>
                      ) : null}
                    </Space>
                  }
                  description={
                    <Space direction="vertical" size={0} style={{ width: '100%' }}>
                      <Paragraph
                        ellipsis={{ rows: 2 }}
                        style={{ marginBottom: 4, fontSize: 12, color: '#595959' }}
                      >
                        {notification.message}
                      </Paragraph>
                      <Text type="secondary" style={{ fontSize: 11 }}>
                        {dayjs(notification.createdAt).fromNow()}
                      </Text>
                    </Space>
                  }
                />
                {!notification.isRead && (
                  <Tooltip title="Mark as read">
                    <Button
                      type="text"
                      size="small"
                      icon={<CheckOutlined />}
                      loading={markingRead === notification.notificationId}
                      onClick={(e) => {
                        e.stopPropagation();
                        handleMarkAsRead(notification.notificationId);
                      }}
                    />
                  </Tooltip>
                )}
              </List.Item>
            )}
          />
        )}
      </div>

      {/* Footer */}
      {notifications.length > 0 && (
        <>
          <Divider style={{ margin: '8px 0' }} />
          <div style={{ textAlign: 'center', paddingBottom: 8 }}>
            <Button
              type="link"
              onClick={() => {
                setOpen(false);
                router.push('/settings/notifications');
              }}
            >
              Notification Settings
            </Button>
          </div>
        </>
      )}
    </div>
  );

  return (
    <Popover
      content={content}
      trigger="click"
      open={open}
      onOpenChange={setOpen}
      placement="bottomRight"
      arrow={false}
    >
      {/* Use red dot instead of count - simpler UX, no need for exact count */}
      <Badge dot={unreadCount > 0} offset={[-2, 2]}>
        <Button
          type="text"
          icon={<BellOutlined style={{ fontSize: 20 }} />}
          style={{ padding: '4px 8px' }}
        />
      </Badge>
    </Popover>
  );
}
