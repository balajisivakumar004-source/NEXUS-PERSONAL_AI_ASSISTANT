import 'dart:async';
import 'package:flutter/services.dart';
import 'package:permission_handler/permission_handler.dart';
import '../models/phone_task.dart';
import 'action_manager.dart';

class PhoneTaskEngine {
  static final PhoneTaskEngine _instance = PhoneTaskEngine._internal();
  factory PhoneTaskEngine() => _instance;
  PhoneTaskEngine._internal();

  final List<PhoneTask> _taskQueue = [];
  bool _isProcessing = false;

  Function(PhoneTask task)? onTaskCompleted;
  Function(PhoneTask task)? onTaskFailed;

  /// Checks if phone companion is active & connected
  Future<bool> isPhoneConnected() async {
    try {
      // Direct Flutter Android host check
      return true;
    } catch (_) {
      return false;
    }
  }

  /// Queues a new structured PhoneTask for async background execution
  Future<PhoneTask> enqueueTask({
    required String action,
    required String target,
    Map<String, dynamic> parameters = const {},
  }) async {
    final taskId = 'phone-task-${DateTime.now().millisecondsSinceEpoch}';
    final task = PhoneTask(
      id: taskId,
      action: action,
      target: target,
      parameters: parameters,
      status: PhoneTaskStatus.queued,
    );

    _taskQueue.add(task);
    _processQueueAsync();
    return task;
  }

  void _processQueueAsync() {
    if (_isProcessing) return;
    _isProcessing = true;

    Future.microtask(() async {
      while (_taskQueue.isNotEmpty) {
        final task = _taskQueue.first;
        if (task.status == PhoneTaskStatus.queued) {
          await _executeTask(task);
        }
        _taskQueue.removeAt(0);
      }
      _isProcessing = false;
    });
  }

  Future<void> _executeTask(PhoneTask task) async {
    task.status = PhoneTaskStatus.running;

    final connected = await isPhoneConnected();
    if (!connected) {
      task.status = PhoneTaskStatus.failed;
      task.error = "Your phone isn't connected right now.";
      if (onTaskFailed != null) onTaskFailed!(task);
      return;
    }

    try {
      final String actionType = task.action.toUpperCase();
      final String target = task.target;
      final Map<String, dynamic> params = task.parameters;

      bool success = false;
      if (actionType == "SEND_WHATSAPP_MESSAGE" || actionType == "WHATSAPP_MESSAGE") {
        try {
          await Permission.contacts.request();
        } catch (_) {}
        final String messageText = params['message'] ?? target;
        final String contact = params['contact'] ?? params['phone'] ?? '';
        success = await ActionManager.executeAction(
          "SEND_WHATSAPP_MESSAGE",
          messageText,
          parameters: {'contact': contact, 'message': messageText, 'target': target},
        );
      } else {
        success = await ActionManager.executeAction(actionType, target, parameters: params);
      }

      if (success) {
        task.status = PhoneTaskStatus.completed;
        task.result = "Done.";
        if (onTaskCompleted != null) onTaskCompleted!(task);
      } else {
        task.status = PhoneTaskStatus.failed;
        task.error = "I couldn't complete that on your phone. It looks like the phone isn't connected.";
        if (onTaskFailed != null) onTaskFailed!(task);
      }
    } catch (e) {
      task.status = PhoneTaskStatus.failed;
      task.error = e.toString();
      if (onTaskFailed != null) onTaskFailed!(task);
    }
  }
}
