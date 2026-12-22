import { createPaneFields } from './dialogs/pane-fields.js';
import { createConfirmAction } from './dialogs/confirm.js';
import { createConfirmRestart } from './dialogs/restart.js';
import { createOpenWorkspaceMinimums } from './dialogs/workspace-minimums.js';
import { createPaneSettingsDialog, createNicknameDialog } from './dialogs/pane-settings.js';
import { createShellDialog } from './dialogs/shell.js';
import { createOpenAddPane } from './dialogs/add-pane.js';
import { createWorkspacePicker } from './dialogs/new-workspace.js';
import { createOpenSettings } from './dialogs/settings.js';

export function createDialogs(dialog, options) {
  const paneFields = createPaneFields(dialog, options);
  const services = { ...options, ...paneFields };
  const confirmAction = createConfirmAction(dialog, services);
  const confirmRestart = createConfirmRestart(dialog, { ...services, confirmAction });
  const openWorkspaceMinimums = createOpenWorkspaceMinimums(dialog, services);
  const nicknameDialog = createNicknameDialog(dialog, services);
  const paneSettingsDialog = createPaneSettingsDialog(dialog, services);
  const shellDialog = createShellDialog(dialog, services);
  const openRecipe = createOpenAddPane(dialog, { ...services, shellDialog });
  const pick = createWorkspacePicker(dialog, { ...services, openRecipe });
  const openNewWorkspace = () => pick(true);
  const openAddPane = id => id ? openRecipe(id) : pick(false);
  const openSettings = createOpenSettings(dialog, services);

  return { nicknameDialog, confirmAction, confirmRestart, openWorkspaceMinimums, paneSettingsDialog, shellDialog, openNewWorkspace, openAddPane, openSettings };
}
