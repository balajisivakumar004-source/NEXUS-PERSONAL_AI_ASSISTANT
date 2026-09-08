import 'action_result.dart';

class Message {
  final String id;
  final String conversationId;
  final String userId;
  final String deviceId;
  final String sender;
  final String content;
  final int timestamp;
  final String messageType;
  final String syncStatus;
  final ActionResult? actionResult;

  Message({
    required this.id,
    required this.conversationId,
    required this.userId,
    required this.deviceId,
    required this.sender,
    required this.content,
    required this.timestamp,
    required this.messageType,
    required this.syncStatus,
    this.actionResult,
  });

  factory Message.fromJson(Map<String, dynamic> json) {
    return Message(
      id: json['message_id'] ?? json['id'] ?? '',
      conversationId: json['conversation_id'] ?? 'default_session',
      userId: json['user_id'] ?? 'authenticated_user',
      deviceId: json['device_id'] ?? json['device'] ?? 'phone',
      sender: json['sender'] ?? json['role'] ?? 'user',
      content: json['message_content'] ?? json['content'] ?? '',
      timestamp: json['timestamp'] ?? DateTime.now().millisecondsSinceEpoch,
      messageType: json['message_type'] ?? 'text',
      syncStatus: json['sync_status'] ?? 'synced',
      actionResult: json['action_result'] != null
          ? ActionResult.fromJson(json['action_result'])
          : null,
    );
  }

  Map<String, dynamic> toJson() {
    return {
      'message_id': id,
      'id': id,
      'conversation_id': conversationId,
      'user_id': userId,
      'device_id': deviceId,
      'device': deviceId,
      'sender': sender,
      'role': sender,
      'message_content': content,
      'content': content,
      'timestamp': timestamp,
      'message_type': messageType,
      'sync_status': syncStatus,
      if (actionResult != null) 'action_result': actionResult!.toJson(),
    };
  }
}
