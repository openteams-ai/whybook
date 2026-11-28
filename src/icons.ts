import { LabIcon } from '@jupyterlab/ui-components';

/**
 * The icons of the Whybook. The view's own icon is an orange tile, in
 * the colour of JupyterLab's notebook icon, with a cell prompt that holds a
 * question: `[?]`. The side panel icons are filled 24 px glyphs in the grey
 * of JupyterLab's own side panel icons. The sources and the candidates they
 * were chosen from are in design/icons/.
 */

export const epiIcon = new LabIcon({
  name: 'whybook:epinotebook',
  svgstr:
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" viewBox="0 0 22 22"><rect x="1.5" y="1.5" width="19" height="19" rx="4.2" fill="#F37626" class="jp-notebook-icon-color"/><g fill="none" stroke="#fff" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M6.7 5.7H5.2v10.6h1.5M15.3 5.7h1.5v10.6h-1.5"/><path d="M9 8.7a2.1 2.1 0 1 1 3.1 1.8c-.7.4-1.1.9-1.1 1.7v.2"/></g><circle cx="11" cy="15" r="1.1" fill="#fff"/></svg>'
});

/**
 * The view's `[?]` without its tile, in the grey of the status bar's icons:
 * the status bar item that counts the agents' runs that go on.
 */
export const agentRunIcon = new LabIcon({
  name: 'whybook:agent-run',
  svgstr:
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" viewBox="0 0 22 22" fill="none"><g stroke="#616161" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" class="jp-icon3"><path d="M6.7 4.7H4.2v12.6h2.5M15.3 4.7h2.5v12.6h-2.5"/><path d="M8.9 8.4a2.1 2.1 0 1 1 3.1 1.8c-.7.4-1.1.9-1.1 1.7v.3"/></g><circle cx="10.9" cy="15" r="1.15" fill="#616161" class="jp-icon3"/></svg>'
});

/**
 * A line that splits into three, in the grey of the status bar's icons: the
 * branches that run at once, in the menu bar of Jupyter Notebook 7.
 */
export const parallelIcon = new LabIcon({
  name: 'whybook:parallel',
  svgstr:
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" viewBox="0 0 24 24"><g fill="none" stroke="#616161" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round" class="jp-icon3"><path d="M12 21v-7M12 14 5.5 8V3.5M12 14V3.5M12 14l6.5-6V3.5"/></g></svg>'
});

/**
 * Three squares filled and one empty, as the Exploration panel draws one
 * square for each column and fills those that the cells use: the columns
 * explored, in the menu bar of Jupyter Notebook 7.
 */
export const exploredIcon = new LabIcon({
  name: 'whybook:explored',
  svgstr:
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" viewBox="0 0 24 24"><g fill="#616161" class="jp-icon3"><rect x="3" y="3" width="8" height="8" rx="1.5"/><rect x="13" y="3" width="8" height="8" rx="1.5"/><rect x="3" y="13" width="8" height="8" rx="1.5"/></g><rect x="13.9" y="13.9" width="6.2" height="6.2" rx="1" fill="none" stroke="#616161" stroke-width="1.8" class="jp-icon3"/></svg>'
});

export const variablesIcon = new LabIcon({
  name: 'whybook:variables',
  svgstr:
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" viewBox="0 0 24 24"><g fill="none" stroke="#616161" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round" class="jp-icon3"><path d="M9 4h-.9C6.8 4 6 4.8 6 6.1v3.3c0 1.2-.8 2.1-2 2.6 1.2.5 2 1.4 2 2.6v3.3C6 19.2 6.8 20 8.1 20H9"/><path d="M15 4h.9C17.2 4 18 4.8 18 6.1v3.3c0 1.2.8 2.1 2 2.6-1.2.5-2 1.4-2 2.6v3.3c0 1.3-.8 2.1-2.1 2.1H15"/></g><circle cx="12" cy="12" r="2.3" fill="#616161" class="jp-icon3"/></svg>'
});

export const databaseIcon = new LabIcon({
  name: 'whybook:database',
  svgstr:
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" viewBox="0 0 24 24"><g fill="#616161" class="jp-icon3"><ellipse cx="12" cy="5.6" rx="8" ry="3.1"/><path d="M4 8.4v3.7c0 1.7 3.6 3.1 8 3.1s8-1.4 8-3.1V8.4c-1.6 1.3-4.6 2.1-8 2.1s-6.4-.8-8-2.1z"/><path d="M4 14.6v3.8c0 1.7 3.6 3.1 8 3.1s8-1.4 8-3.1v-3.8c-1.6 1.3-4.6 2.1-8 2.1s-6.4-.8-8-2.1z"/></g></svg>'
});

export const explorationIcon = new LabIcon({
  name: 'whybook:exploration',
  svgstr:
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" viewBox="0 0 24 24"><path fill="#616161" fill-rule="evenodd" class="jp-icon3" d="M12 2a10 10 0 1 1 0 20 10 10 0 0 1 0-20zm4.6 5.4-6.5 2.7-2.7 6.5 6.5-2.7zM12 10.7a1.3 1.3 0 1 1 0 2.6 1.3 1.3 0 0 1 0-2.6z"/></svg>'
});

/**
 * "mic_none" of Google's Material Icons (Apache 2.0), for asking a question
 * by voice: a microphone drawn in outline, as light as the help icon below.
 */
export const microphoneIcon = new LabIcon({
  name: 'whybook:microphone',
  svgstr:
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24"><path fill="#616161" class="jp-icon3" d="M12 14c1.66 0 2.99-1.34 2.99-3L15 5c0-1.66-1.34-3-3-3S9 3.34 9 5v6c0 1.66 1.34 3 3 3zm-1.2-9.1c0-.66.54-1.2 1.2-1.2.66 0 1.2.54 1.2 1.2l-.01 6.2c0 .66-.53 1.2-1.19 1.2-.66 0-1.2-.54-1.2-1.2V4.9zm6.5 6.1c0 3-2.54 5.1-5.3 5.1S6.7 14 6.7 11H5c0 3.41 2.72 6.23 6 6.72V21h2v-3.28c3.28-.48 6-3.3 6-6.72h-1.7z"/></svg>'
});

/**
 * "help_outline" of Google's Material Icons (Apache 2.0), for the help of a
 * setting: a question mark in a ring that keeps 2 of its 24 units clear of
 * each edge, so that no size cuts it.
 */
export const helpIcon = new LabIcon({
  name: 'whybook:help',
  svgstr:
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24"><path fill="#616161" class="jp-icon3" d="M11 18h2v-2h-2v2zm1-16C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm0 18c-4.41 0-8-3.59-8-8s3.59-8 8-8 8 3.59 8 8-3.59 8-8 8zm0-14c-2.21 0-4 1.79-4 4h2c0-1.1.9-2 2-2s2 .9 2 2c0 2-3 1.75-3 5h2c0-2.25 3-2.5 3-5 0-2.21-1.79-4-4-4z"/></svg>'
});

/**
 * "mark-github" of GitHub's Octicons (MIT), in the grey of JupyterLab's own
 * icons: the chip of a GitHub URL shows it before the owner and the
 * repository (design iteration 1.143).
 */
export const githubIcon = new LabIcon({
  name: 'whybook:github',
  svgstr:
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16"><path fill="#616161" class="jp-icon3" d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0016 8c0-4.42-3.58-8-8-8z"/></svg>'
});

/**
 * The icon of the Check-up, a stethoscope drawn in outline in the grey of
 * JupyterLab's own icons (design iteration 1.68). The head of the Check-up
 * shows it beside the name, and a notebook's tab fades into it while the
 * pointer is on the tab (../style/checkup.css), so that the two read as one
 * place. It is `checkup-b-stethoscope.svg` of design/icons/, one of five
 * candidates there.
 */
export const checkupIcon = new LabIcon({
  name: 'whybook:checkup',
  svgstr:
    '<svg xmlns="http://www.w3.org/2000/svg" width="16" viewBox="0 0 24 24" fill="none"><g stroke="#616161" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" class="jp-icon3"><path d="M5.5 2.5h-1a2 2 0 0 0-2 2V8a5 5 0 0 0 10 0V4.5a2 2 0 0 0-2-2h-1M7.5 13v2a5.75 5.75 0 0 0 11.5 0v-1.8"/><circle cx="19" cy="10.2" r="3"/></g></svg>'
});
