'use client';

/**
 * Admin Panel Layout Component
 *
 * Admin navigation menu and layout.
 *
 * Features:
 * - Side navigation with admin menu items
 * - Top header with admin user info and logout
 * - Responsive layout with collapsible sidebar
 * - Role-based menu visibility (viewer/operator/superadmin)
 * - Breadcrumb navigation (supports custom overrides via useAdminBreadcrumb)
 * - Admin branding/styling
 *
 * Security:
 * - Requires admin authentication (separate from customer portal)
 * - Shows current admin user email and role
 * - Logout clears admin token
 */

import React, { useState, useEffect, createContext, useContext } from 'react';
import { useRouter, usePathname } from 'next/navigation';
import { Layout, Menu, Avatar, Dropdown, Space, Tag, Breadcrumb, Alert } from 'antd';
import type { MenuProps } from 'antd';
import {
  DashboardOutlined,
  TeamOutlined,
  AuditOutlined,
  SettingOutlined,
  LogoutOutlined,
  UserOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  HomeOutlined,
  QuestionCircleOutlined,
} from '@ant-design/icons';
import { Icon, Logo } from '@/components/Logo';
import { adminTokenManager } from '@/services/admin-api-client';

const { Header, Sider, Content } = Layout;

// Breadcrumb context for dynamic breadcrumbs from child pages
interface BreadcrumbItem {
  title: React.ReactNode;
  href?: string;
}

interface BreadcrumbContextType {
  items: BreadcrumbItem[];
  setItems: (items: BreadcrumbItem[]) => void;
}

const AdminBreadcrumbContext = createContext<BreadcrumbContextType>({
  items: [],
  setItems: () => {},
});

export const useAdminBreadcrumb = () => useContext(AdminBreadcrumbContext);

interface AdminUser {
  user_id: string;
  email: string;
  username: string;
  roles: string[];
}

interface AdminLayoutProps {
  children: React.ReactNode;
}

export const AdminLayout: React.FC<AdminLayoutProps> = ({ children }) => {
  const router = useRouter();
  const pathname = usePathname();

  const [collapsed, setCollapsed] = useState(false);
  const [adminUser, setAdminUser] = useState<AdminUser | null>(null);
  const [customBreadcrumbs, setCustomBreadcrumbs] = useState<BreadcrumbItem[]>([]);

  // Reset custom breadcrumbs when pathname changes
  useEffect(() => {
    setCustomBreadcrumbs([]);
  }, [pathname]);

  // Set document title for admin portal
  useEffect(() => {
    document.title = 'Lassare Admin Portal';
  }, []);

  // Validate admin token and redirect to login if invalid
  useEffect(() => {
    const validateAndRefreshToken = async () => {
      const adminToken = adminTokenManager.getAdminToken();

      // Check if token exists
      if (!adminToken) {
        router.push('/admin/login');
        return;
      }

      try {
        // Validate JWT format (3 parts separated by dots)
        const tokenParts = adminToken.split('.');
        if (tokenParts.length !== 3) {
          console.error('Invalid admin token format: expected JWT with 3 parts');
          adminTokenManager.clearAllTokens();
          router.push('/admin/login');
          return;
        }

        // Decode JWT payload (base64url decode)
        const payload = JSON.parse(
          atob(tokenParts[1].replace(/-/g, '+').replace(/_/g, '/'))
        );

        // Validate required claims
        if (!payload.sub || !payload.email || !payload.exp) {
          console.error('Invalid admin token: missing required claims');
          adminTokenManager.clearAllTokens();
          router.push('/admin/login');
          return;
        }

        // Check if token is expired - try to refresh if we have a refresh token
        const now = Math.floor(Date.now() / 1000);
        if (payload.exp < now) {
          console.warn('Admin token expired, attempting refresh...');
          const refreshed = await adminTokenManager.refreshTokens();
          if (!refreshed) {
            adminTokenManager.clearAllTokens();
            router.push('/admin/login');
            return;
          }
          // Token refreshed, re-validate
          const newToken = adminTokenManager.getAdminToken();
          if (newToken) {
            const newParts = newToken.split('.');
            const newPayload = JSON.parse(
              atob(newParts[1].replace(/-/g, '+').replace(/_/g, '/'))
            );
            setAdminUser({
              user_id: newPayload.sub || '',
              email: newPayload.email || '',
              username: newPayload['cognito:username'] || newPayload.email || '',
              roles: newPayload['cognito:groups'] || [],
            });
          }
          return;
        }

        // Verify token is from admin pool (check issuer or email domain)
        const email = payload.email || '';
        if (!email.endsWith('@lassare.com') && !email.endsWith('@stooj.co')) {
          console.error('Invalid admin token: not from authorized domain');
          adminTokenManager.clearAllTokens();
          router.push('/admin/login');
          return;
        }

        // Extract admin user info from validated token
        setAdminUser({
          user_id: payload.sub || '',
          email: payload.email || '',
          username: payload['cognito:username'] || payload.email || '',
          roles: payload['cognito:groups'] || [],
        });
      } catch (error) {
        console.error('Failed to validate admin token:', error);
        adminTokenManager.clearAllTokens();
        router.push('/admin/login');
      }
    };

    validateAndRefreshToken();
  }, [router]);

  // Logout handler
  const handleLogout = () => {
    adminTokenManager.clearAllTokens();
    router.push('/admin/login');
  };

  // Admin user dropdown menu
  const userMenuItems: MenuProps['items'] = [
    {
      key: 'profile',
      label: (
        <Space direction="vertical" size={0}>
          <strong>{adminUser?.email}</strong>
          <Space>
            {adminUser?.roles.map(role => (
              <Tag key={role} color="blue" style={{ margin: 0 }}>
                {role}
              </Tag>
            ))}
          </Space>
        </Space>
      ),
      disabled: true,
    },
    {
      type: 'divider',
    },
    {
      key: 'logout',
      icon: <LogoutOutlined />,
      label: 'Logout',
      onClick: handleLogout,
    },
  ];

  // Admin navigation menu items
  // Note: Webhooks/DLQ menu removed in Phase 56 - customers can self-serve
  const menuItems: MenuProps['items'] = [
    {
      key: '/admin/dashboard',
      icon: <DashboardOutlined />,
      label: 'Dashboard',
      onClick: () => router.push('/admin/dashboard'),
    },
    {
      key: '/admin/companies',
      icon: <TeamOutlined />,
      label: 'Companies',
      onClick: () => router.push('/admin/companies'),
    },
    {
      key: '/admin/audit-log',
      icon: <AuditOutlined />,
      label: 'Audit Log',
      onClick: () => router.push('/admin/audit-log'),
    },
    {
      type: 'divider',
    },
    {
      key: '/admin/settings',
      icon: <SettingOutlined />,
      label: 'Settings',
      onClick: () => router.push('/admin/settings'),
      disabled: true, // Not implemented yet
    },
    {
      type: 'divider',
    },
    {
      key: '/admin/docs',
      icon: <QuestionCircleOutlined />,
      label: 'Help & Docs',
      onClick: () => router.push('/admin/docs/admin-portal'),
    },
  ];

  // Generate breadcrumb from pathname (or use custom breadcrumbs if set by child page)
  const getBreadcrumbItems = () => {
    const homeItem = {
      title: (
        <span onClick={() => router.push('/admin/dashboard')} style={{ cursor: 'pointer' }}>
          <HomeOutlined /> Home
        </span>
      ),
    };

    // Use custom breadcrumbs if set by child page
    if (customBreadcrumbs.length > 0) {
      return [
        homeItem,
        ...customBreadcrumbs.map((item, index) => ({
          title: item.href ? (
            <span onClick={() => router.push(item.href!)} style={{ cursor: 'pointer' }}>
              {item.title}
            </span>
          ) : (
            <span>{item.title}</span>
          ),
        })),
      ];
    }

    // Auto-generate breadcrumbs from pathname
    const pathSegments = pathname.split('/').filter(Boolean);
    const items = [homeItem];

    // Simple breadcrumb mapping (English only for admin)
    const breadcrumbLabels: Record<string, string> = {
      dashboard: 'Dashboard',
      companies: 'Companies',
      'audit-log': 'Audit Log',
      settings: 'Settings',
      docs: 'Documentation',
    };

    pathSegments.forEach((segment, index) => {
      if (segment === 'admin') return; // Skip 'admin' segment

      const path = '/' + pathSegments.slice(0, index + 1).join('/');
      const isLast = index === pathSegments.length - 1;
      const label = breadcrumbLabels[segment] || segment;

      items.push({
        title: isLast ? (
          <span>{label}</span>
        ) : (
          <span onClick={() => router.push(path)} style={{ cursor: 'pointer' }}>
            {label}
          </span>
        ),
      });
    });

    return items;
  };

  if (!adminUser) {
    return null; // Loading or not authenticated
  }

  const siderWidth = collapsed ? 80 : 200;

  return (
    <Layout style={{ minHeight: '100vh' }}>
      {/* Sidebar - Fixed position */}
      <Sider
        trigger={null}
        collapsible
        collapsed={collapsed}
        style={{
          background: '#001529',
          overflow: 'auto',
          height: '100vh',
          position: 'fixed',
          left: 0,
          top: 0,
          bottom: 0,
          zIndex: 101,
        }}
      >
        {/* Logo/Branding */}
        <div
          style={{
            height: '64px',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            background: 'rgba(255, 255, 255, 0.1)',
            cursor: 'pointer',
          }}
          onClick={() => router.push('/admin/dashboard')}
        >
          {collapsed ? (
            <Icon variant="mark" size={32} />
          ) : (
            <Space direction="vertical" size={4} align="center">
              <Logo variant="white" height={28} />
              <Space size={4}>
                <span style={{ color: 'rgba(255, 255, 255, 0.65)', fontSize: '11px', fontWeight: 500, letterSpacing: '0.5px' }}>
                  ADMIN
                </span>
                {process.env.NEXT_PUBLIC_API_URL?.includes('-dev') && (
                  <Tag color="orange" style={{ margin: 0, fontWeight: 600, fontSize: '9px', lineHeight: '14px', padding: '0 4px' }}>DEV:{process.env.NEXT_PUBLIC_GIT_BRANCH}</Tag>
                )}
                {process.env.NEXT_PUBLIC_API_URL?.includes('-staging') && (
                  <Tag color="purple" style={{ margin: 0, fontWeight: 600, fontSize: '9px', lineHeight: '14px', padding: '0 4px' }}>STAGING</Tag>
                )}
              </Space>
            </Space>
          )}
        </div>

        {/* Navigation Menu */}
        <Menu
          theme="dark"
          mode="inline"
          selectedKeys={[pathname]}
          items={menuItems}
          style={{ marginTop: '16px' }}
        />
      </Sider>

      <Layout style={{ marginLeft: siderWidth, transition: 'margin-left 0.2s', height: '100vh', overflow: 'auto' }}>
        {/* Top Header - Sticky */}
        <Header
          style={{
            padding: '0 24px',
            background: '#fff',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            boxShadow: '0 1px 4px rgba(0,21,41,.08)',
            position: 'sticky',
            top: 0,
            zIndex: 100,
            flexShrink: 0,
          }}
        >
          <Space>
            {/* Collapse Trigger */}
            {React.createElement(collapsed ? MenuUnfoldOutlined : MenuFoldOutlined, {
              className: 'trigger',
              onClick: () => setCollapsed(!collapsed),
              style: { fontSize: '18px', cursor: 'pointer' },
            })}

            {/* Page Title/Breadcrumb */}
            <Breadcrumb items={getBreadcrumbItems()} />
          </Space>

          {/* Admin User Dropdown */}
          <Dropdown menu={{ items: userMenuItems }} placement="bottomRight" trigger={['click']}>
            <Space style={{ cursor: 'pointer' }}>
              <Avatar icon={<UserOutlined />} />
              <span>{adminUser.email}</span>
            </Space>
          </Dropdown>
        </Header>

        {/* Warning Banner */}
        <div style={{ padding: '16px 24px 0' }}>
          <Alert
            message="Admin Panel"
            description="You are in the admin panel. All actions are logged and auditable."
            type="warning"
            showIcon
            closable
            style={{ marginBottom: '16px' }}
          />
        </div>

        {/* Main Content */}
        <Content
          style={{
            margin: '0 24px 24px',
            padding: 0,
            minHeight: 280,
          }}
        >
          <AdminBreadcrumbContext.Provider
            value={{
              items: customBreadcrumbs,
              setItems: setCustomBreadcrumbs,
            }}
          >
            {children}
          </AdminBreadcrumbContext.Provider>
        </Content>
      </Layout>
    </Layout>
  );
};

export default AdminLayout;
