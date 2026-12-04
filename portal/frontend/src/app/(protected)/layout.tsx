/**
 * Protected Layout
 *
 * Layout for authenticated pages with:
 * - Side navigation
 * - Header with user menu
 * - Protected route enforcement
 *
 * All pages under /dashboard, /api-keys, /requests, /team, /analytics
 * should be wrapped in this layout.
 */

'use client';

import React, { useEffect, createContext, useContext, useState } from 'react';
import { useRouter, usePathname } from 'next/navigation';
import { Layout, Menu, Avatar, Dropdown, Space, Typography, Breadcrumb, Tag } from 'antd';
import type { MenuProps } from 'antd';
import {
  DashboardOutlined,
  KeyOutlined,
  ApiOutlined,
  TeamOutlined,
  BarChartOutlined,
  SettingOutlined,
  UserOutlined,
  LogoutOutlined,
  ProjectOutlined,
  LockOutlined,
  ClockCircleOutlined,
  BellOutlined,
  AuditOutlined,
  HistoryOutlined,
  ContactsOutlined,
  HomeOutlined,
  ArrowLeftOutlined,
  MailOutlined,
  CheckCircleOutlined,
  MessageOutlined,
  BookOutlined,
} from '@ant-design/icons';

import { useAuth } from '@/contexts/AuthContext';
import { Logo } from '@/components/Logo';
import NotificationBell from '@/components/NotificationBell';
import { TermsUpdateBanner } from '@/components/TermsUpdateBanner';
import { PendingClosureBannerAuto } from '@/components/PendingClosureBanner';
import McpIcon from '@/components/icons/McpIcon';

const { Header, Sider, Content } = Layout;
const { Text } = Typography;

// Breadcrumb context for dynamic breadcrumbs from child pages
interface BreadcrumbItem {
  title: React.ReactNode;
  href?: string;
}

interface BreadcrumbContextType {
  items: BreadcrumbItem[];
  setItems: (items: BreadcrumbItem[]) => void;
}

const BreadcrumbContext = createContext<BreadcrumbContextType>({
  items: [],
  setItems: () => {},
});

export const useBreadcrumb = () => useContext(BreadcrumbContext);

// Breadcrumb labels for auto-generation from pathname
const breadcrumbLabels: Record<string, string> = {
  dashboard: 'Dashboard',
  projects: 'Projects',
  requests: 'Requests',
  analytics: 'Analytics',
  team: 'Team',
  settings: 'Settings',
  company: 'Company',
  approvers: 'Approvers',
  email: 'Email',
  'api-keys': 'API Keys',
  webhooks: 'Webhooks',
  security: 'Security',
  sessions: 'Sessions',
  notifications: 'Notifications',
  usage: 'Usage',
  audit: 'Audit Log',
  profile: 'Profile',
  policies: 'Policies',
  activity: 'Activity',
  integrations: 'Integrations',
  'developer-setup': 'Agent Setup',
  ask: 'Ask',
};

export default function ProtectedLayout({
  children,
}: {
  children: React.ReactNode;
}): React.JSX.Element | null {
  const router = useRouter();
  const pathname = usePathname();
  const { user, isAuthenticated, isLoading, signOut } = useAuth();

  // Breadcrumb state - can be overridden by child pages
  const [customBreadcrumbs, setCustomBreadcrumbs] = useState<BreadcrumbItem[]>([]);

  // Generate breadcrumb from pathname (auto-generated, can be overridden)
  const generateBreadcrumbs = (): BreadcrumbItem[] => {
    if (customBreadcrumbs.length > 0) {
      return customBreadcrumbs;
    }

    if (!pathname) return [];

    const segments = pathname.split('/').filter(Boolean);
    const items: BreadcrumbItem[] = [];

    let currentPath = '';
    segments.forEach((segment, index) => {
      currentPath += `/${segment}`;
      const isLast = index === segments.length - 1;

      // Skip dynamic segments like [id] - they'll be handled by custom breadcrumbs
      if (segment.startsWith('[') || segment.match(/^(proj_|env_|key_)/)) {
        return;
      }

      // Skip "ask" segment - it's just a folder for Ask-mode pages, not a real route
      if (segment === 'ask') {
        return;
      }

      const label = breadcrumbLabels[segment] || segment;

      items.push({
        title: label,
        href: isLast ? undefined : currentPath,
      });
    });

    return items;
  };

  // Redirect to signin if not authenticated
  useEffect(() => {
    if (!isLoading && !isAuthenticated) {
      router.push(`/auth/signin?redirect=${encodeURIComponent(pathname || '/dashboard')}`);
    }
  }, [isLoading, isAuthenticated, router, pathname]);

  // Reset custom breadcrumbs when pathname changes
  useEffect(() => {
    setCustomBreadcrumbs([]);
  }, [pathname]);

  if (isLoading) {
    return (
      <div className="loading-container">
        <Text>Loading...</Text>
      </div>
    );
  }

  if (!user) {
    return null;
  }

  // Check if user is a coder (limited sidebar)
  const isCoder = user.role === 'coder' || user.role === 'member';

  // ASK_ONLY_MODE: simplified sidebar for the Ask product
  // (Dashboard, Agent Setup, Profile, Settings; hides Projects, Requests, Team, Approvers)
  const showSimplifiedSidebar = process.env.NEXT_PUBLIC_ASK_ONLY_MODE === 'true';

  // Ask-specific menu items (simplified sidebar), routed to /ask/* pages
  const askMenuItems: MenuProps['items'] = [
    {
      key: '/ask/dashboard',
      icon: <DashboardOutlined />,
      label: 'Dashboard',
      onClick: () => router.push('/ask/dashboard'),
    },
    {
      key: '/developer-setup',
      icon: <McpIcon size={14} />,
      label: 'Agent Setup',
      onClick: () => router.push('/developer-setup'),
    },
    {
      key: '/ask/profile',
      icon: <UserOutlined />,
      label: 'Profile',
      onClick: () => router.push('/ask/profile'),
    },
    {
      key: '/ask/settings',
      icon: <SettingOutlined />,
      label: 'Settings',
      onClick: () => router.push('/ask/settings'),
    },
    { type: 'divider' },
    {
      key: 'help',
      icon: <BookOutlined />,
      label: 'Help',
      children: [
        {
          key: 'help-docs',
          icon: <BookOutlined />,
          label: 'Documentation',
          onClick: () => window.open('https://github.com/lassare-hq/agent-configs', '_blank'),
        },
        {
          key: 'help-status',
          icon: <CheckCircleOutlined />,
          label: 'System Status',
          onClick: () => window.open('https://status.lassare.com', '_blank'),
        },
        {
          key: 'help-feedback',
          icon: <MessageOutlined />,
          label: 'Feedback',
          onClick: () => window.open('https://github.com/lassare-hq/agent-configs/issues', '_blank'),
        },
        {
          key: 'help-support',
          icon: <MailOutlined />,
          label: 'Contact Support',
          onClick: () => window.open('mailto:support@lassare.com'),
        },
      ],
    },
  ];

  // Side menu items (full portal)
  // Main menu = Core workflow (daily use)
  // Settings submenu = Configuration (occasional)
  // Coders only see Dashboard + Agent Setup (their core workflow)
  const fullMenuItems: MenuProps['items'] = [
    {
      key: '/dashboard',
      icon: <DashboardOutlined />,
      label: 'Dashboard',
      onClick: () => router.push('/dashboard'),
    },
    {
      key: '/developer-setup',
      icon: <McpIcon size={14} />,
      label: 'Agent Setup',
      onClick: () => router.push('/developer-setup'),
    },
    // Hide these from coders - they don't have access
    ...(!isCoder ? [
      {
        key: '/projects',
        icon: <ProjectOutlined />,
        label: 'Projects',
        onClick: () => router.push('/projects'),
      },
      {
        key: '/requests',
        icon: <AuditOutlined />,
        label: 'Requests',
        onClick: () => router.push('/requests'),
      },
      {
        key: '/analytics',
        icon: <BarChartOutlined style={{ color: '#bfbfbf' }} />,
        label: (
          <span style={{ color: '#bfbfbf' }}>
            Analytics <Tag color="default" style={{ fontSize: '10px', marginLeft: 4 }}>Soon</Tag>
          </span>
        ),
        disabled: true,
      },
      {
        key: '/team',
        icon: <TeamOutlined />,
        label: 'Team',
        onClick: () => router.push('/team'),
      },
      {
        key: '/approvers',
        icon: <ContactsOutlined />,
        label: 'Approvers',
        onClick: () => router.push('/approvers'),
      },
    ] : []),
    // Hide settings from coders
    ...(!isCoder ? [{
      key: '/settings',
      icon: <SettingOutlined />,
      label: 'Settings',
      children: [
        {
          key: '/settings/overview',
          icon: <SettingOutlined />,
          label: 'Overview',
          onClick: () => router.push('/settings'),
        },
        {
          key: '/profile',
          icon: <UserOutlined />,
          label: 'Profile',
          onClick: () => router.push('/profile'),
        },
        {
          key: '/settings/company',
          icon: <TeamOutlined />,
          label: 'Company',
          onClick: () => router.push('/settings/company'),
        },
        {
          key: '/settings/email',
          icon: <MailOutlined />,
          label: 'Email',
          onClick: () => router.push('/settings/email'),
        },
        {
          key: '/settings/api-keys',
          icon: <KeyOutlined />,
          label: 'API Keys',
          onClick: () => router.push('/settings/api-keys'),
        },
        {
          key: '/settings/webhooks',
          icon: <ApiOutlined />,
          label: 'Webhooks',
          onClick: () => router.push('/settings/webhooks'),
        },
        {
          key: '/settings/security',
          icon: <LockOutlined />,
          label: 'Security',
          onClick: () => router.push('/settings/security'),
        },
        {
          key: '/settings/sessions',
          icon: <ClockCircleOutlined />,
          label: 'Sessions',
          onClick: () => router.push('/settings/sessions'),
        },
        {
          key: '/settings/notifications',
          icon: <BellOutlined />,
          label: 'Notifications',
          onClick: () => router.push('/settings/notifications'),
        },
        {
          key: '/settings/audit',
          icon: <HistoryOutlined />,
          label: 'Audit Log',
          onClick: () => router.push('/settings/audit'),
        },
      ],
    }] : []),
    { type: 'divider' },
    {
      key: 'help',
      icon: <BookOutlined />,
      label: 'Help',
      children: [
        {
          key: 'help-docs',
          icon: <BookOutlined />,
          label: 'Documentation',
          onClick: () => window.open('https://github.com/lassare-hq/agent-configs', '_blank'),
        },
        {
          key: 'help-status',
          icon: <CheckCircleOutlined />,
          label: 'System Status',
          onClick: () => window.open('https://status.lassare.com', '_blank'),
        },
        {
          key: 'help-feedback',
          icon: <MessageOutlined />,
          label: 'Feedback',
          onClick: () => window.open('https://github.com/lassare-hq/agent-configs/issues', '_blank'),
        },
        {
          key: 'help-support',
          icon: <MailOutlined />,
          label: 'Contact Support',
          onClick: () => window.open('mailto:support@lassare.com'),
        },
      ],
    },
  ];

  // Use Ask menu for simplified sidebar, full menu otherwise
  const menuItems = showSimplifiedSidebar ? askMenuItems : fullMenuItems;

  // User dropdown menu - simplified for Ask mode (no Settings link)
  const userMenuItems: MenuProps['items'] = showSimplifiedSidebar
    ? [
        {
          key: 'profile',
          icon: <UserOutlined />,
          label: 'Profile',
          onClick: () => router.push('/ask/profile'),
        },
        {
          type: 'divider',
        },
        {
          key: 'signout',
          icon: <LogoutOutlined />,
          label: 'Sign Out',
          onClick: () => signOut(),
          danger: true,
        },
      ]
    : [
        {
          key: 'profile',
          icon: <UserOutlined />,
          label: 'Profile',
          onClick: () => router.push('/profile'),
        },
        {
          key: 'settings',
          icon: <SettingOutlined />,
          label: 'Settings',
          onClick: () => router.push('/settings'),
        },
        {
          type: 'divider',
        },
        {
          key: 'signout',
          icon: <LogoutOutlined />,
          label: 'Sign Out',
          onClick: () => signOut(),
          danger: true,
        },
      ];

  // Get selected menu key based on current pathname
  const getSelectedKeys = () => {
    if (!pathname) return showSimplifiedSidebar ? ['/ask/dashboard'] : ['/dashboard'];

    // Ask-specific paths
    if (pathname.startsWith('/ask/dashboard')) return ['/ask/dashboard'];
    if (pathname.startsWith('/ask/profile')) return ['/ask/profile'];
    if (pathname.startsWith('/ask/settings')) return ['/ask/settings'];

    // Main menu items
    if (pathname.startsWith('/projects')) return ['/projects'];
    if (pathname.startsWith('/requests')) return ['/requests'];
    if (pathname.startsWith('/analytics')) return ['/analytics'];
    if (pathname.startsWith('/team')) return ['/team'];
    if (pathname.startsWith('/approvers')) return ['/approvers'];
    if (pathname.startsWith('/developer-setup')) return ['/developer-setup'];

    // Settings submenu items
    if (pathname.startsWith('/settings/company')) return ['/settings/company'];
    if (pathname.startsWith('/settings/email')) return ['/settings/email'];
    if (pathname.startsWith('/settings/api-keys')) return ['/settings/api-keys'];
    if (pathname.startsWith('/settings/webhooks')) return ['/settings/webhooks'];
    if (pathname.startsWith('/settings/security')) return ['/settings/security'];
    if (pathname.startsWith('/settings/sessions')) return ['/settings/sessions'];
    if (pathname.startsWith('/settings/notifications')) return ['/settings/notifications'];
    if (pathname.startsWith('/settings/audit')) return ['/settings/audit'];
    if (pathname === '/settings') return ['/settings/overview'];
    if (pathname.startsWith('/settings')) return ['/settings'];
    if (pathname.startsWith('/profile')) return showSimplifiedSidebar ? ['/ask/profile'] : ['/profile'];

    // Legacy paths - redirect to new locations (keep for backwards compat)
    if (pathname.startsWith('/webhooks')) return ['/settings/webhooks'];
    if (pathname.startsWith('/api-keys')) return ['/settings/api-keys'];
    if (pathname.startsWith('/dashboard')) return showSimplifiedSidebar ? ['/ask/dashboard'] : ['/dashboard'];

    return showSimplifiedSidebar ? ['/ask/dashboard'] : ['/dashboard'];
  };

  const selectedKeys = getSelectedKeys();
  const openKeys = pathname?.startsWith('/settings') ? ['settings'] : [];

  return (
    <Layout style={{ minHeight: '100vh' }}>
      {/* Side Navigation */}
      <Sider
        theme="light"
        width={240}
        style={{
          overflow: 'auto',
          height: '100vh',
          position: 'fixed',
          left: 0,
          top: 0,
          bottom: 0,
          display: 'flex',
          flexDirection: 'column',
          boxShadow: '2px 0 8px rgba(0, 0, 0, 0.06)',
        }}
      >
        {/* Logo + Environment Tag */}
        <div
          style={{
            height: '64px',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'flex-start',
            gap: '8px',
            borderBottom: '1px solid #f0f0f0',
            padding: '0 24px',
          }}
        >
          <Logo variant="black" height={32} onClick={() => router.push(showSimplifiedSidebar ? '/ask/dashboard' : '/dashboard')} />
          {process.env.NEXT_PUBLIC_API_URL?.includes('-dev') && (
            <Tag color="orange" style={{ margin: 0, fontWeight: 600, fontSize: '10px' }}>DEV:{process.env.NEXT_PUBLIC_GIT_BRANCH}</Tag>
          )}
          {process.env.NEXT_PUBLIC_API_URL?.includes('-staging') && (
            <Tag color="purple" style={{ margin: 0, fontWeight: 600, fontSize: '10px' }}>STAGING</Tag>
          )}
        </div>

        {/* Menu */}
        <Menu
          mode="inline"
          selectedKeys={selectedKeys}
          defaultOpenKeys={openKeys}
          items={menuItems}
          style={{ borderRight: 0, flex: 1 }}
        />

      </Sider>

      {/* Main Content */}
      <Layout style={{ marginLeft: 240, background: '#fff', height: '100vh', overflow: 'auto' }}>
        {/* Header - Fixed at top */}
        <Header
          style={{
            background: '#fff',
            padding: '0 24px',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            borderBottom: '1px solid #f0f0f0',
            position: 'sticky',
            top: 0,
            zIndex: 100,
            flexShrink: 0,
          }}
        >
          {/* Left: Back arrow + Breadcrumb navigation */}
          <Space size="middle">
            {/* Subtle back arrow - navigates to parent */}
            {generateBreadcrumbs().length > 0 && (
              <ArrowLeftOutlined
                onClick={() => {
                  const crumbs = generateBreadcrumbs();
                  // Go to last breadcrumb with href, or dashboard
                  const parentCrumb = [...crumbs].reverse().find(c => c.href);
                  router.push(parentCrumb?.href || (showSimplifiedSidebar ? '/ask/dashboard' : '/dashboard'));
                }}
                style={{
                  cursor: 'pointer',
                  color: '#8c8c8c',
                  fontSize: '14px',
                }}
              />
            )}
            <Breadcrumb
              items={[
                {
                  title: (
                    <span
                      onClick={() => router.push(showSimplifiedSidebar ? '/ask/dashboard' : '/dashboard')}
                      style={{ cursor: 'pointer' }}
                    >
                      <HomeOutlined />
                    </span>
                  ),
                },
                ...generateBreadcrumbs().map((item) => ({
                  title: item.href ? (
                    <span
                      onClick={() => router.push(item.href!)}
                      style={{ cursor: 'pointer' }}
                    >
                      {item.title}
                    </span>
                  ) : (
                    <span>{item.title}</span>
                  ),
                })),
              ]}
            />
          </Space>

          {/* Right: Notifications + User menu */}
          <Space size="middle">
            {/* Notification Bell - hidden for Ask mode (no notifications) */}
            {!showSimplifiedSidebar && <NotificationBell />}

            {/* User Menu */}
            <Dropdown menu={{ items: userMenuItems }} placement="bottomRight">
              <div style={{ cursor: 'pointer', display: 'flex', alignItems: 'center', gap: '12px' }}>
                <Avatar
                  size={40}
                  icon={<UserOutlined />}
                  src={user.avatarUrl}
                  style={{ backgroundColor: '#1890ff' }}
                />
                <div style={{ display: 'flex', flexDirection: 'column', justifyContent: 'center' }}>
                  <Text strong style={{ fontSize: '14px', lineHeight: '20px' }}>
                    {user.fullName || user.email}
                  </Text>
                  <Text type="secondary" style={{ fontSize: '12px', lineHeight: '16px' }}>
                    {user.fullName ? `${user.email} • ` : ''}
                    {user.role === 'admin' ? 'Admin' : (user.role === 'coder' || user.role === 'member') ? 'Coder' : 'Developer'}
                  </Text>
                </div>
              </div>
            </Dropdown>
          </Space>
        </Header>

        {/* Content */}
        <Content
          style={{
            padding: 24,
            background: '#fff',
          }}
        >
          {/* Terms Update Banner - shown when terms need re-acceptance */}
          <TermsUpdateBanner />
          {/* Pending Closure Banner - shown when account is pending closure */}
          <PendingClosureBannerAuto />
          <BreadcrumbContext.Provider
            value={{
              items: customBreadcrumbs,
              setItems: setCustomBreadcrumbs,
            }}
          >
            {children}
          </BreadcrumbContext.Provider>
        </Content>
      </Layout>
    </Layout>
  );
}
