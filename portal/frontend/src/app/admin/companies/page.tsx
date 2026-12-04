'use client';

/**
 * Admin Companies List Page
 *
 * Admin companies list page with filters.
 *
 * Features:
 * - List all companies with resource counts
 * - Filter by status (active, suspended, pending closure, deleted)
 * - Sort by created_at, company_name
 * - View company details
 * - DLQ status indicators
 * - Circuit breaker health warnings
 *
 * Security:
 * - Requires admin authentication with viewer+ role
 * - Uses separate admin API endpoints
 */

import React, { useState, useEffect } from 'react';
import Link from 'next/link';
import {
  Table,
  Tag,
  Button,
  Input,
  Select,
  Space,
  Tooltip,
  Statistic,
  Row,
  Col,
  Card,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import {
  SearchOutlined,
  ReloadOutlined,
  WarningOutlined,
  CheckCircleOutlined,
  ClearOutlined,
  DeleteOutlined,
} from '@ant-design/icons';
import adminApi from '@/services/admin-api-client';

const { Option } = Select;

interface CompanySummary {
  company_id: string;
  company_name: string;
  owner_email: string;
  created_at: string;
  status: 'active' | 'suspended' | 'pending_closure' | 'deleted';
  user_count: number;
  active_webhooks: number;
  dlq_entries: number;
  circuit_breaker_open: boolean;
}

interface CompanyListResponse {
  companies: CompanySummary[];
  total_count: number; // Global total (for top cards)
  filtered_count: number; // Filtered count (for pagination)
  active_count: number;
}

export default function AdminCompaniesPage() {
  // State
  const [loading, setLoading] = useState(true);
  const [data, setData] = useState<CompanyListResponse>({
    companies: [],
    total_count: 0,
    filtered_count: 0,
    active_count: 0,
  });

  const [searchText, setSearchText] = useState('');
  const [debouncedSearchText, setDebouncedSearchText] = useState('');
  const [statusFilter, setStatusFilter] = useState<string | null>(null);
  const [sortBy, setSortBy] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);

  // Reset all filters to defaults
  const resetFilters = () => {
    setSearchText('');
    setDebouncedSearchText('');
    setStatusFilter(null);
    setSortBy(null);
    setPage(1);
  };

  // Debounce search text to avoid too many API calls
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearchText(searchText);
      setPage(1); // Reset to first page when search changes
    }, 500);

    return () => clearTimeout(timer);
  }, [searchText]);

  // Fetch companies
  const fetchCompanies = async () => {
    setLoading(true);

    try {
      // Build query params
      const params: Record<string, string> = {
        sort_by: sortBy,
        limit: pageSize.toString(),
        offset: ((page - 1) * pageSize).toString(),
      };

      if (statusFilter) {
        params.status_filter = statusFilter;
      }

      // Add search query parameter for server-side search
      if (debouncedSearchText.trim()) {
        params.search = debouncedSearchText.trim();
      }

      // Call real backend API via admin API client
      const response = await adminApi.get<CompanyListResponse>('/admin/companies', {
        params,
      });

      setData(response.data);
    } catch (error) {
      console.error('Failed to fetch companies:', error);
    } finally {
      setLoading(false);
    }
  };

  // Load data on mount and when filters change
  useEffect(() => {
    fetchCompanies();
  }, [statusFilter, sortBy, page, pageSize, debouncedSearchText]);

  // Table columns
  const columns: ColumnsType<CompanySummary> = [
    {
      title: 'Company',
      dataIndex: 'company_name',
      key: 'company_name',
      sorter: (a, b) => a.company_name.localeCompare(b.company_name),
      render: (name: string, record: CompanySummary) => (
        <Space direction="vertical" size={0}>
          <Link
            href={`/admin/companies/${record.company_id}`}
            style={{ color: '#1890ff', fontWeight: 500 }}
          >
            {name}
          </Link>
          <span style={{ fontSize: '12px', color: '#999' }}>{record.company_id}</span>
        </Space>
      ),
    },
    {
      title: 'Owner',
      dataIndex: 'owner_email',
      key: 'owner_email',
    },
    {
      title: 'Users',
      dataIndex: 'user_count',
      key: 'user_count',
      width: 80,
      align: 'center' as const,
    },
    {
      title: 'Status',
      dataIndex: 'status',
      key: 'status',
      render: (status: string, record: CompanySummary) => {
        let color = 'green';
        let icon = <CheckCircleOutlined />;
        let label = status.toUpperCase();

        if (status === 'suspended') {
          color = 'red';
          icon = <WarningOutlined />;
        } else if (status === 'pending_closure') {
          color = 'orange';
          icon = <DeleteOutlined />;
          label = 'PENDING CLOSURE';
        } else if (status === 'deleted') {
          color = 'default';
          icon = <DeleteOutlined />;
        }

        return (
          <Tag color={color} icon={icon}>
            {label}
          </Tag>
        );
      },
    },
    {
      title: 'Health',
      key: 'health',
      render: (_, record: CompanySummary) => (
        <Space>
          {record.dlq_entries > 0 && (
            <Tooltip title={`${record.dlq_entries} DLQ entries`}>
              <Tag color="orange" icon={<WarningOutlined />}>
                DLQ: {record.dlq_entries}
              </Tag>
            </Tooltip>
          )}
          {record.circuit_breaker_open && (
            <Tooltip title="Circuit breaker open">
              <Tag color="red" icon={<WarningOutlined />}>
                CB OPEN
              </Tag>
            </Tooltip>
          )}
          {record.dlq_entries === 0 && !record.circuit_breaker_open && (
            <Tag color="green" icon={<CheckCircleOutlined />}>
              Healthy
            </Tag>
          )}
        </Space>
      ),
    },
    {
      title: 'Created',
      dataIndex: 'created_at',
      key: 'created_at',
      width: 180,
      render: (date: string) => {
        const d = new Date(date);
        return (
          <span style={{ fontSize: '12px', whiteSpace: 'nowrap' }}>
            {d.toLocaleDateString()} {d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })} UTC
          </span>
        );
      },
      sorter: (a, b) => new Date(a.created_at).getTime() - new Date(b.created_at).getTime(),
    },
  ];

  return (
    <div style={{ padding: '24px' }}>
      {/* Page Header */}
      <div style={{ marginBottom: '24px' }}>
        <h1>Companies</h1>
        <p style={{ color: '#666' }}>Manage all customer companies</p>
      </div>

      {/* Statistics Cards */}
      <Row gutter={16} style={{ marginBottom: '24px' }}>
        <Col span={12}>
          <Card>
            <Statistic
              title="Total Companies"
              value={data.total_count}
              prefix={<CheckCircleOutlined />}
            />
          </Card>
        </Col>
        <Col span={12}>
          <Card>
            <Statistic
              title="Active"
              value={data.active_count}
              valueStyle={{ color: '#3f8600' }}
              prefix={<CheckCircleOutlined />}
            />
          </Card>
        </Col>
      </Row>

      {/* Filters and Search */}
      <Card style={{ marginBottom: '16px' }}>
        <Space size="middle" style={{ width: '100%', justifyContent: 'space-between' }}>
          <Space>
            <Input
              placeholder="Search by name, email, or ID"
              prefix={<SearchOutlined />}
              value={searchText}
              onChange={e => setSearchText(e.target.value)}
              style={{ width: 300 }}
              allowClear
            />

            <Select
              placeholder="Filter by status"
              value={statusFilter}
              onChange={setStatusFilter}
              style={{ width: 170 }}
              allowClear
            >
              <Option value="active">Active</Option>
              <Option value="suspended">Suspended</Option>
              <Option value="pending_closure">Pending Closure</Option>
              <Option value="deleted">Deleted</Option>
            </Select>

            <Select
              placeholder="Sort by"
              value={sortBy || undefined}
              onChange={setSortBy}
              style={{ width: 150 }}
              allowClear
            >
              <Option value="created_at">Created Date</Option>
              <Option value="company_name">Name</Option>
            </Select>
          </Space>

          <Space>
            <Button icon={<ClearOutlined />} onClick={resetFilters}>
              Reset Filters
            </Button>
            <Button icon={<ReloadOutlined />} onClick={fetchCompanies}>
              Refresh
            </Button>
          </Space>
        </Space>
      </Card>

      {/* Companies Table */}
      <Card>
        <Table
          columns={columns}
          dataSource={data.companies}
          rowKey="company_id"
          loading={loading}
          pagination={{
            current: page,
            pageSize: pageSize,
            total: data.filtered_count,
            showSizeChanger: true,
            showTotal: total => `Total: ${total} companies`,
            onChange: (newPage, newPageSize) => {
              setPage(newPage);
              setPageSize(newPageSize || 50);
            },
          }}
        />
      </Card>
    </div>
  );
}
