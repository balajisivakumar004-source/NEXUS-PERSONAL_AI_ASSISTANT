import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:permission_handler/permission_handler.dart';
import 'package:intl/intl.dart';

class NotificationService {
  static final NotificationService _instance = NotificationService._internal();
  factory NotificationService() => _instance;
  NotificationService._internal();

  final FlutterLocalNotificationsPlugin _notificationsPlugin = FlutterLocalNotificationsPlugin();

  Future<void> initNotification() async {
    try {
      if (await Permission.notification.isDenied) {
        await Permission.notification.request();
      }

      const AndroidInitializationSettings initializationSettingsAndroid =
          AndroidInitializationSettings('@mipmap/ic_launcher');

      const InitializationSettings initializationSettings = InitializationSettings(
        android: initializationSettingsAndroid,
      );

      await _notificationsPlugin.initialize(
        settings: initializationSettings,
      );
    } catch (_) {}
  }

  Future<void> showNotification({
    int id = 0,
    required String title,
    required String body,
    String? payload,
  }) async {
    try {
      final AndroidNotificationDetails androidPlatformChannelSpecifics =
          AndroidNotificationDetails(
        'nexus_schedules_channel',
        'NEXUS Schedule Reminders',
        channelDescription: 'Notifications for upcoming classes, reminders and AI schedules',
        importance: Importance.max,
        priority: Priority.high,
        showWhen: true,
        enableVibration: true,
        color: const Color(0xFF00F5C4),
      );

      final NotificationDetails platformChannelSpecifics = NotificationDetails(
        android: androidPlatformChannelSpecifics,
      );

      await _notificationsPlugin.show(
        id: id,
        title: title,
        body: body,
        notificationDetails: platformChannelSpecifics,
        payload: payload,
      );
    } catch (_) {}
  }

  /// Schedules a local notification at a specific date and time
  Future<void> scheduleNotificationAt({
    required int id,
    required String title,
    required String body,
    required DateTime scheduledDate,
  }) async {
    final now = DateTime.now();
    final difference = scheduledDate.difference(now);

    final formattedTime = DateFormat('MMM d, y - hh:mm a').format(scheduledDate);

    // 1. Immediate confirmation notification
    await showNotification(
      id: id + 9999,
      title: '⏰ Reminder Set!',
      body: '"$title" scheduled for $formattedTime',
    );

    // 2. Delayed notification trigger at exact Date & Time
    if (difference.isNegative) {
      await showNotification(
        id: id,
        title: '🔔 REMINDER: $title',
        body: body,
      );
    } else {
      Timer(difference, () async {
        await showNotification(
          id: id,
          title: '🔔 REMINDER: $title',
          body: body.isNotEmpty ? body : 'It is time for your scheduled reminder: $title',
        );
      });
    }
  }

  Future<void> cancelNotification(int id) async {
    try {
      await _notificationsPlugin.cancel(id: id);
      await _notificationsPlugin.cancel(id: id + 9999);
    } catch (_) {}
  }
}
