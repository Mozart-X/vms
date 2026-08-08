from django.urls import path

from . import api, views

app_name = 'fleet'

urlpatterns = [
    # ---- pages ----
    path('', views.dashboard, name='dashboard'),
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),

    # ---- vehicles ----
    path('api/bootstrap/', api.bootstrap, name='bootstrap'),
    path('api/vehicles/', api.vehicle_list, name='vehicle_list'),
    path('api/vehicles/create/', api.vehicle_save, name='vehicle_create'),
    path('api/vehicles/<int:pk>/', api.vehicle_detail, name='vehicle_detail'),
    path('api/vehicles/<int:pk>/save/', api.vehicle_save, name='vehicle_update'),
    path('api/vehicles/<int:pk>/delete/', api.vehicle_delete, name='vehicle_delete'),
    path('api/vehicles/<int:pk>/renew/', api.vehicle_renew, name='vehicle_renew'),
    path('api/vehicles/<int:pk>/note/', api.vehicle_note, name='vehicle_note'),
    path('api/vehicles/<int:pk>/tyre-change/', api.tyre_change, name='tyre_change'),
    path('api/attachments/<int:pk>/delete/', api.attachment_delete, name='attachment_delete'),
    path('api/activity/', api.activity_feed, name='activity_feed'),

    # ---- export ----
    path('export/excel/', api.export_excel, name='export_excel'),

    # ---- users ----
    path('api/users/', api.user_list, name='user_list'),
    path('api/users/create/', api.user_save, name='user_create'),
    path('api/users/<int:pk>/save/', api.user_save, name='user_update'),
    path('api/users/<int:pk>/delete/', api.user_delete, name='user_delete'),

    # ---- notifications / SMS ----
    path('api/sms/', api.sms_config, name='sms_config'),
    path('api/sms/save/', api.sms_config_save, name='sms_config_save'),
    path('api/sms/recipients/create/', api.recipient_save, name='recipient_create'),
    path('api/sms/recipients/<int:pk>/save/', api.recipient_save, name='recipient_update'),
    path('api/sms/recipients/<int:pk>/delete/', api.recipient_delete, name='recipient_delete'),
    path('api/sms/test/', api.sms_test, name='sms_test'),
    path('api/sms/run/', api.sms_run, name='sms_run'),
]
