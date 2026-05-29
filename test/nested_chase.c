#include <stdio.h>
#include <stdlib.h>

typedef struct NodeA {
    int value;
    struct NodeA* next;
} NodeA;

typedef struct NodeB {
    int value;
    struct NodeB* next;
} NodeB;

NodeA* build_list_a(int n) {
    NodeA* head = NULL;
    NodeA* tail = NULL;
    for (int i = 0; i < n; i++) {
        NodeA* node = malloc(sizeof(NodeA));
        node->value = i;
        node->next = NULL;
        if (tail) tail->next = node;
        else head = node;
        tail = node;
    }
    return head;
}

NodeB* build_list_b(int n) {
    NodeB* head = NULL;
    NodeB* tail = NULL;
    for (int i = 0; i < n; i++) {
        NodeB* node = malloc(sizeof(NodeB));
        node->value = i * 2;
        node->next = NULL;
        if (tail) tail->next = node;
        else head = node;
        tail = node;
    }
    return head;
}

int main() {
    NodeA* list_a = build_list_a(500000);
    NodeB* list_b = build_list_b(500000);

    int sum = 0;

    // First pointer chase - list A
    NodeA* a = list_a;
    while (a != NULL) {
        sum += a->value;
        a = a->next;
    }

    // Second pointer chase - list B
    NodeB* b = list_b;
    while (b != NULL) {
        sum += b->value;
        b = b->next;
    }

    printf("Sum: %d\n", sum);
    return 0;
}