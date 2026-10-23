import { Navigate, useParams } from 'react-router-dom'

import { isSettingsSection } from '@/features/settings/settingsSections'
import { SettingsView } from '@/features/settings/SettingsView'
import { routePaths } from '@/app/routePaths'

export function SettingsRoute() {
  const { section } = useParams()
  if (!isSettingsSection(section)) {
    return <Navigate to={routePaths.settingsSection('learning')} replace />
  }
  return <SettingsView section={section} />
}
