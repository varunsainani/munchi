// The first, long address of the site. Links that were already sent go on working.
export default {
  fetch(request) {
    const { pathname, search } = new URL(request.url);
    return Response.redirect("https://munchi-app.pages.dev" + pathname + search, 301);
  },
};
