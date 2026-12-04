'use client';

/**
 * Admin Docs Page
 *
 * Set up markdown rendering in admin portal.
 *
 * Renders markdown documentation from docs/operations/ directory.
 * Uses react-markdown with GitHub-flavored markdown support.
 *
 * Features:
 * - Markdown rendering with GFM tables, code blocks, etc.
 * - Syntax highlighting for code blocks
 * - Navigation sidebar for docs structure
 * - Breadcrumb navigation
 */

import React, { useState, useEffect } from 'react';
import { useParams } from 'next/navigation';
import { Card, Spin, Alert, Typography, Divider, Breadcrumb, Space } from 'antd';
import {
  HomeOutlined,
  FileTextOutlined,
  BookOutlined,
} from '@ant-design/icons';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import rehypeHighlight from 'rehype-highlight';
import type { Components } from 'react-markdown';
import { DocsLayout } from '@/components/admin/DocsLayout';

// Import highlight.js styles for syntax highlighting
import 'highlight.js/styles/github.css';

const { Title, Paragraph, Text } = Typography;

// Docs manifest - maps slugs to file paths and titles
const DOCS_MANIFEST: Record<string, { file: string; title: string; description?: string }> = {
  'admin-portal': {
    file: 'admin-portal.md',
    title: 'Admin Guide',
    description: 'Complete guide for Lassare admin operations',
  },
};

// Custom components for markdown rendering
const markdownComponents: Components = {
  h1: ({ children }) => <Title level={1}>{children}</Title>,
  h2: ({ children }) => <Title level={2} style={{ marginTop: '32px' }}>{children}</Title>,
  h3: ({ children }) => <Title level={3} style={{ marginTop: '24px' }}>{children}</Title>,
  h4: ({ children }) => <Title level={4} style={{ marginTop: '16px' }}>{children}</Title>,
  p: ({ children }) => <Paragraph style={{ fontSize: '15px', lineHeight: 1.7 }}>{children}</Paragraph>,
  hr: () => <Divider />,
  table: ({ children }) => (
    <div style={{ overflowX: 'auto', marginBottom: '16px' }}>
      <table style={{
        width: '100%',
        borderCollapse: 'collapse',
        fontSize: '14px',
      }}>
        {children}
      </table>
    </div>
  ),
  th: ({ children }) => (
    <th style={{
      padding: '12px 16px',
      textAlign: 'left',
      borderBottom: '2px solid #f0f0f0',
      backgroundColor: '#fafafa',
      fontWeight: 600,
    }}>
      {children}
    </th>
  ),
  td: ({ children }) => (
    <td style={{
      padding: '12px 16px',
      borderBottom: '1px solid #f0f0f0',
    }}>
      {children}
    </td>
  ),
  code: ({ className, children, ...props }) => {
    const isInline = !className;
    if (isInline) {
      return (
        <Text code style={{ fontSize: '13px' }}>
          {children}
        </Text>
      );
    }
    return (
      <code className={className} {...props}>
        {children}
      </code>
    );
  },
  pre: ({ children }) => (
    <pre style={{
      backgroundColor: '#f6f8fa',
      padding: '16px',
      borderRadius: '6px',
      overflow: 'auto',
      fontSize: '13px',
      lineHeight: 1.5,
      marginBottom: '16px',
    }}>
      {children}
    </pre>
  ),
  ul: ({ children }) => (
    <ul style={{ paddingLeft: '24px', marginBottom: '16px' }}>{children}</ul>
  ),
  ol: ({ children }) => (
    <ol style={{ paddingLeft: '24px', marginBottom: '16px' }}>{children}</ol>
  ),
  li: ({ children }) => (
    <li style={{ marginBottom: '8px', lineHeight: 1.6 }}>{children}</li>
  ),
  blockquote: ({ children }) => (
    <blockquote style={{
      borderLeft: '4px solid #1890ff',
      paddingLeft: '16px',
      marginLeft: 0,
      color: '#666',
      fontStyle: 'italic',
    }}>
      {children}
    </blockquote>
  ),
  a: ({ href, children }) => (
    <a href={href} target={href?.startsWith('http') ? '_blank' : undefined} rel="noopener noreferrer">
      {children}
    </a>
  ),
  strong: ({ children }) => <Text strong>{children}</Text>,
};

export default function AdminDocsPage() {
  const params = useParams();
  const slugArray = params?.slug as string[] | undefined;
  const slug = slugArray?.join('/') || 'admin-portal';

  const [content, setContent] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const docInfo = DOCS_MANIFEST[slug];

  useEffect(() => {
    const fetchDoc = async () => {
      setLoading(true);
      setError(null);

      if (!docInfo) {
        setError(`Documentation not found: ${slug}`);
        setLoading(false);
        return;
      }

      try {
        // Fetch markdown from public folder
        const response = await fetch(`/docs/${docInfo.file}`);
        if (!response.ok) {
          throw new Error(`Failed to load documentation: ${response.status}`);
        }
        const text = await response.text();
        setContent(text);
      } catch (err) {
        console.error('Failed to fetch doc:', err);
        setError(err instanceof Error ? err.message : 'Failed to load documentation');
      } finally {
        setLoading(false);
      }
    };

    fetchDoc();
  }, [slug, docInfo]);

  // Get breadcrumb items
  const breadcrumbItems = [
    {
      title: (
        <Space>
          <HomeOutlined />
          <span>Admin</span>
        </Space>
      ),
      href: '/admin/dashboard',
    },
    {
      title: (
        <Space>
          <BookOutlined />
          <span>Docs</span>
        </Space>
      ),
      href: '/admin/docs/admin-portal',
    },
    {
      title: docInfo?.title || slug,
    },
  ];

  if (loading) {
    return (
      <DocsLayout activeKey={slug}>
        <div style={{ textAlign: 'center', padding: '48px' }}>
          <Spin size="large" />
          <div style={{ marginTop: '16px', color: '#999' }}>Loading documentation...</div>
        </div>
      </DocsLayout>
    );
  }

  if (error || !content) {
    return (
      <DocsLayout activeKey={slug}>
        <Alert
          type="error"
          message="Documentation Not Found"
          description={error || 'The requested documentation page could not be found.'}
          showIcon
          style={{ maxWidth: '600px', margin: '48px auto' }}
        />
      </DocsLayout>
    );
  }

  return (
    <DocsLayout activeKey={slug}>
      <Card
        title={
          <Space>
            <FileTextOutlined />
            <span>{docInfo?.title || 'Documentation'}</span>
          </Space>
        }
        extra={
          <Breadcrumb items={breadcrumbItems} />
        }
        style={{ marginBottom: '24px' }}
      >
        <div className="markdown-body">
          <ReactMarkdown
            remarkPlugins={[remarkGfm]}
            rehypePlugins={[rehypeHighlight]}
            components={markdownComponents}
          >
            {content}
          </ReactMarkdown>
        </div>
      </Card>
    </DocsLayout>
  );
}
