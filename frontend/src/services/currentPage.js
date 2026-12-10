/*
  The page the person is on, as its iAppsControl menu (e.g. "FMCG_ADMIN_TEAM").

  services/auth.js sends it with every request (header X-ShelfVoice-Page; media links get
  ?sv_page=). When iAppsControl gave this person that admin page, the server runs the page's
  requests with admin rights, so the page shows what it shows an admin. It can't give more than
  iAppsControl does: the server only honours a page the person holds.

  Its own file, so auth.js and permissions.js can both use it without importing each other.
*/
let currentMenu = null;

export const setCurrentMenu = (menu) => {
  currentMenu = menu || null;
};

export const getCurrentMenu = () => currentMenu;
