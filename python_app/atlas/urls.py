from django.urls import include, path

from . import public_views, views

urlpatterns = [
    path("", public_views.home, name="home"),
    path("atlas/", public_views.directory, name="directory"),
    path("trace/", public_views.trace, name="trace"),
    path("categories/", public_views.categories, name="categories"),
    path("categories/<slug:category_slug>/", public_views.directory, name="category_directory"),
    path("p/<str:public_id>/", views.passport, name="passport"),
    path("passport/<str:public_id>/", views.passport),
    # Legacy Worker paths resolve the same stable passport identifier. A future
    # migration must explicitly map legacy D1 entity identifiers before cutover.
    path("artisan/<str:public_id>/", views.passport),
    path("village/<str:public_id>/", views.passport),
    path("material/<str:public_id>/", views.passport),
    path("batch/<str:public_id>/", views.passport),
    path("supplier/<str:public_id>/", views.passport),
    path("farmer/<str:public_id>/", views.passport),
    path("", include("atlas.qr_urls")),
    path("bimi.svg", views.bimi, name="bimi"),
    path("atlas.css", public_views.atlas_css, name="atlas_css"),
    path("robots.txt", public_views.robots, name="robots"),
    path("sitemap.xml", public_views.sitemap, name="sitemap"),
    # Directory and informational paths use explicit allowlists in the view.
    *[
        path(f"{slug}/", public_views.directory, {"directory_slug": slug}, name=f"directory_{slug}")
        for slug in public_views.DIRECTORY_MAP
    ],
    path("directory/<slug:directory_slug>/", public_views.directory, name="entity_directory"),
    path("<slug:slug>/", public_views.info, name="info"),
]
