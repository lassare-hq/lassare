/**
 * Activity Filters Component
 *
 * Filter controls for activity log:
 * - Channel type (email, Slack, webhook)
 * - Status (sent, failed)
 * - Date range
 *
 * Unified Notification Channel Architecture
 */

'use client';

import React from 'react';
import {
  Space,
  Select,
  DatePicker,
  Button,
} from 'antd';
import {
  FilterOutlined,
  ClearOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';

const { RangePicker } = DatePicker;

interface ActivityFiltersState {
  channel: string | null;
  status: string | null;
  startDate: string | null;
  endDate: string | null;
}

interface ActivityFiltersProps {
  filters: ActivityFiltersState;
  onChange: (filters: Partial<ActivityFiltersState>) => void;
}

const CHANNEL_OPTIONS = [
  { value: 'email', label: 'Email' },
  { value: 'slack', label: 'Slack' },
  { value: 'webhook', label: 'Webhook' },
];

const STATUS_OPTIONS = [
  { value: 'sent', label: 'Sent' },
  { value: 'failed', label: 'Failed' },
  { value: 'pending', label: 'Pending' },
];

export default function ActivityFilters({
  filters,
  onChange,
}: ActivityFiltersProps): React.JSX.Element {
  const handleChannelChange = (value: string | null) => {
    onChange({ channel: value });
  };

  const handleStatusChange = (value: string | null) => {
    onChange({ status: value });
  };

  const handleDateRangeChange = (dates: [dayjs.Dayjs | null, dayjs.Dayjs | null] | null) => {
    if (dates && dates[0] && dates[1]) {
      onChange({
        startDate: dates[0].startOf('day').toISOString(),
        endDate: dates[1].endOf('day').toISOString(),
      });
    } else {
      onChange({
        startDate: null,
        endDate: null,
      });
    }
  };

  const handleClearFilters = () => {
    onChange({
      channel: null,
      status: null,
      startDate: null,
      endDate: null,
    });
  };

  const hasFilters = filters.channel || filters.status || filters.startDate || filters.endDate;

  const dateValue: [dayjs.Dayjs, dayjs.Dayjs] | null =
    filters.startDate && filters.endDate
      ? [dayjs(filters.startDate), dayjs(filters.endDate)]
      : null;

  return (
    <Space wrap>
      <FilterOutlined />

      <Select
        placeholder="All Channels"
        style={{ width: 140 }}
        allowClear
        value={filters.channel}
        onChange={handleChannelChange}
        options={CHANNEL_OPTIONS}
      />

      <Select
        placeholder="All Statuses"
        style={{ width: 120 }}
        allowClear
        value={filters.status}
        onChange={handleStatusChange}
        options={STATUS_OPTIONS}
      />

      <RangePicker
        value={dateValue}
        onChange={handleDateRangeChange}
        presets={[
          { label: 'Last 7 Days', value: [dayjs().subtract(7, 'day'), dayjs()] },
          { label: 'Last 30 Days', value: [dayjs().subtract(30, 'day'), dayjs()] },
          { label: 'Last 90 Days', value: [dayjs().subtract(90, 'day'), dayjs()] },
        ]}
      />

      {hasFilters && (
        <Button
          type="text"
          icon={<ClearOutlined />}
          onClick={handleClearFilters}
        >
          Clear Filters
        </Button>
      )}
    </Space>
  );
}
