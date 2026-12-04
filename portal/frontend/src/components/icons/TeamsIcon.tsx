/**
 * Microsoft Teams Icon
 *
 * Uses Bootstrap Icons' Microsoft Teams icon from react-icons.
 * Compatible with Ant Design icon styling.
 */

import React from 'react';
import { BsMicrosoftTeams } from 'react-icons/bs';

interface TeamsIconProps {
  style?: React.CSSProperties;
  className?: string;
}

export default function TeamsIcon({ style, className }: TeamsIconProps): React.JSX.Element {
  return (
    <span role="img" aria-label="teams" className={className} style={style}>
      <BsMicrosoftTeams style={{ verticalAlign: '-0.125em' }} />
    </span>
  );
}
