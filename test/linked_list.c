#include <stdio.h>
#include <stdlib.h>

typedef struct Node {
    int value;
    struct Node* next;
} Node;

Node* create_list(int n) {
    Node* head = NULL;
    Node* tail = NULL;
    for (int i = 0; i < n; i++) {
        Node* node = malloc(sizeof(Node));
        node->value = i;
        node->next = NULL;
        if (tail) tail->next = node;
        else head = node;
        tail = node;
    }
    return head;
}

int main() {
    Node* head = create_list(100000);

    int sum = 0;
    Node* current = head;
    while (current != NULL) {
        sum += current->value;
        current = current->next;
    }

    printf("Sum: %d\n", sum);
    return 0;
}